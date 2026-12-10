import json
import os
from datetime import datetime, timedelta
from pathlib import Path
import unittest
import uuid

import database
import database_path
from distraction_dna import build_distraction_dna, invalidate_distraction_dna_cache


def _activity(process, title, start, duration, record_id=1, end=None):
    start_time = datetime.fromisoformat(start)
    end_time = end or (start_time + timedelta(seconds=duration)).isoformat(
        timespec="seconds"
    )
    return {
        "id": record_id,
        "process": process,
        "window_title": title,
        "start_time": start_time.isoformat(timespec="seconds"),
        "end_time": end_time,
        "duration_seconds": duration,
    }


class PersonalizedInsightAggregationTests(unittest.TestCase):
    def test_empty_history_reports_unavailable_aggregates_without_zero_claims(self):
        result = build_distraction_dna([])

        self.assertEqual(result["status"], "no_history")
        self.assertFalse(result["application_usage"]["available"])
        self.assertEqual(result["application_usage"]["applications"], [])
        self.assertFalse(result["trends"]["time_of_day_patterns"]["available"])
        self.assertIsNone(
            result["trends"]["time_of_day_patterns"]["overall"][
                "tracked_distraction_share"
            ]
        )

    def test_usage_separates_observed_time_from_distraction_classification(self):
        activities = [
            _activity("Code.exe", "Private project title", "2026-01-01T10:00:00", 60, 1),
            _activity("chrome.exe", "YouTube - Private title", "2026-01-01T10:01:00", 120, 2),
            _activity("chrome.exe", "Google Search - Private title", "2026-01-01T10:03:00", 30, 3),
        ]

        result = build_distraction_dna(activities)
        by_process = {
            item["process"]: item
            for item in result["application_usage"]["applications"]
        }

        self.assertEqual(by_process["Code.exe"]["observed_seconds"], 60)
        self.assertEqual(by_process["Code.exe"]["focused_seconds"], 60)
        self.assertEqual(by_process["chrome.exe"]["observed_seconds"], 150)
        self.assertEqual(by_process["chrome.exe"]["distracted_seconds"], 120)
        self.assertEqual(by_process["chrome.exe"]["neutral_seconds"], 30)
        self.assertNotIn("distraction", by_process["Code.exe"])
        self.assertNotIn("Private title", json.dumps(result))
        self.assertNotIn("window_title", json.dumps(result))

    def test_productive_or_neutral_history_does_not_fabricate_distraction_apps(self):
        result = build_distraction_dna([
            _activity("Code.exe", "project", "2026-01-01T10:00:00", 60, 1),
            _activity("chrome.exe", "Google Search", "2026-01-01T10:01:00", 60, 2),
        ])

        self.assertTrue(result["application_usage"]["available"])
        self.assertEqual(result["distraction"]["episode_count"], 0)
        self.assertEqual(result["distraction"]["common_apps"], [])

    def test_three_day_time_of_day_comparison_uses_classified_exposure(self):
        activities = []
        record_id = 1
        for day in range(1, 4):
            date = f"2026-01-0{day}"
            activities.append(
                _activity("chrome.exe", "YouTube", f"{date}T07:00:00", 600, record_id)
            )
            record_id += 1
            activities.append(
                _activity("Code.exe", "Project", f"{date}T13:00:00", 600, record_id)
            )
            record_id += 1

        patterns = build_distraction_dna(activities)["trends"]["time_of_day_patterns"]
        by_bucket = {item["time_of_day"]: item for item in patterns["buckets"]}

        self.assertTrue(patterns["available"])
        self.assertTrue(by_bucket["morning"]["available"])
        self.assertEqual(by_bucket["morning"]["classified_exposure_seconds"], 1800)
        self.assertEqual(by_bucket["morning"]["tracked_distraction_share"], 1.0)
        self.assertEqual(
            by_bucket["morning"]["comparison_to_observed_average"],
            "above_observed_average",
        )
        self.assertFalse(by_bucket["evening"]["available"])
        self.assertIsNone(by_bucket["evening"]["tracked_distraction_share"])

    def test_time_bucket_splits_cross_boundary_and_local_midnight_intervals(self):
        activities = [
            _activity("Code.exe", "Project", "2026-01-01T11:59:00", 120, 1),
            _activity("Code.exe", "Project", "2026-01-01T23:59:00", 120, 2),
        ]

        patterns = build_distraction_dna(activities)["trends"]["time_of_day_patterns"]
        by_bucket = {item["time_of_day"]: item for item in patterns["buckets"]}

        self.assertEqual(by_bucket["morning"]["focused_seconds"], 60)
        self.assertEqual(by_bucket["afternoon"]["focused_seconds"], 60)
        self.assertEqual(by_bucket["night"]["focused_seconds"], 120)
        self.assertEqual(by_bucket["morning"]["observed_days"], 1)
        self.assertEqual(by_bucket["night"]["observed_days"], 2)

    def test_missing_open_negative_and_zero_records_are_excluded(self):
        activities = [
            _activity("Code.exe", "title", "2026-01-01T10:00:00", 30, 1),
            {"id": 2, "process": "open.exe", "start_time": "2026-01-01T10:01:00", "end_time": None, "duration_seconds": 0},
            {"id": 3, "process": "bad.exe", "start_time": None, "end_time": "2026-01-01T10:02:00", "duration_seconds": 10},
            {"id": 4, "process": "negative.exe", "start_time": "2026-01-01T10:03:00", "end_time": "2026-01-01T10:02:00", "duration_seconds": -10},
            {"id": 5, "process": "zero.exe", "start_time": "2026-01-01T10:03:00", "end_time": "2026-01-01T10:03:00", "duration_seconds": 0},
            _activity("stale.exe", "title", "2026-01-01T10:04:00", 601, 6),
        ]

        result = build_distraction_dna(activities)

        self.assertEqual(result["application_usage"]["record_count"], 1)
        self.assertEqual(result["data_quality"]["excluded_open_records"], 1)
        self.assertEqual(result["data_quality"]["excluded_invalid_timestamp_records"], 1)
        self.assertEqual(result["data_quality"]["excluded_invalid_duration_records"], 2)
        self.assertEqual(result["data_quality"]["excluded_stale_records_over_600_seconds"], 1)

    def test_overlapping_records_are_clipped_for_new_usage_totals(self):
        activities = [
            _activity("Code.exe", "title", "2026-01-01T10:00:00", 60, 1),
            _activity("chrome.exe", "YouTube", "2026-01-01T10:00:30", 60, 2),
        ]

        result = build_distraction_dna(activities)

        self.assertEqual(result["application_usage"]["total_observed_seconds"], 90)
        self.assertEqual(result["data_quality"]["overlap_adjusted_records"], 1)
        self.assertEqual(result["data_quality"]["overlap_seconds_removed"], 30)
        self.assertEqual(result["data_quality"]["activity_records_used"], 2)
        self.assertEqual(
            result["trends"]["time_of_day_patterns"]["overall"][
                "classified_exposure_seconds"
            ],
            90,
        )

    def test_repeated_patterns_require_multiple_observations_across_days(self):
        activities = []
        record_id = 1
        for minute in (0, 2, 4, 6):
            activities.append(
                _activity("Code.exe", "project", f"2026-01-01T10:{minute:02d}:00", 60, record_id)
            )
            record_id += 1
            activities.append(
                _activity("chrome.exe", "YouTube", f"2026-01-01T10:{minute + 1:02d}:00", 60, record_id)
            )
            record_id += 1

        result = build_distraction_dna(activities)

        self.assertEqual(result["distraction"]["common_patterns"], [])
        self.assertIsNotNone(result["distraction"]["pattern_message"])

    def test_manual_focus_comparison_uses_only_finalized_timestamp_overlap(self):
        activities = []
        sessions = []
        record_id = 1
        for day in range(1, 4):
            date = f"2026-01-0{day}"
            start = f"{date}T10:00:00"
            finish = f"{date}T10:10:00"
            sessions.append({
                "status": "completed" if day != 2 else "ended_early",
                "started_at": start,
                "finished_at": finish,
            })
            activities.append(_activity("Code.exe", "project", start, 600, record_id))
            record_id += 1
            activities.append(_activity(
                "chrome.exe", "YouTube", f"{date}T15:00:00", 600, record_id
            ))
            record_id += 1
        sessions.append({
            "status": "active",
            "started_at": "2026-01-04T10:00:00",
            "finished_at": None,
        })

        comparison = build_distraction_dna(
            activities,
            user_focus_sessions=sessions,
        )["focus"]["session_comparison"]

        self.assertTrue(comparison["available"])
        self.assertEqual(comparison["manual_focus_sessions"]["tracked_focus_share"], 1.0)
        self.assertEqual(comparison["outside_recorded_focus_sessions"]["tracked_focus_share"], 0.0)
        self.assertEqual(comparison["manual_focus_sessions"]["finalized_ended_early_sessions"], 1)
        self.assertEqual(comparison["excluded_incomplete_sessions"], 1)
        self.assertNotIn("started_at", json.dumps(comparison))

    def test_insufficient_manual_session_data_is_explicit(self):
        result = build_distraction_dna(
            [_activity("Code.exe", "project", "2026-01-01T10:00:00", 60)],
            user_focus_sessions=[{
                "status": "active",
                "started_at": "2026-01-01T10:00:00",
                "finished_at": None,
            }],
        )

        comparison = result["focus"]["session_comparison"]
        self.assertFalse(comparison["available"])
        self.assertIsNone(comparison["tracked_focus_share_difference"])
        self.assertIn("At least 3 finalized", comparison["message"])


class PersonalizedInsightCacheApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import main
        cls.main = main

    def setUp(self):
        self.database_file = Path(__file__).resolve().parent / f".phase15-{uuid.uuid4().hex}.db"
        self.old_path = os.environ.get(database_path.DATABASE_PATH_ENV)
        os.environ[database_path.DATABASE_PATH_ENV] = str(self.database_file)
        database.init_database()
        invalidate_distraction_dna_cache()
        self.client = self.main.app.test_client()

    def tearDown(self):
        invalidate_distraction_dna_cache()
        if self.old_path is None:
            os.environ.pop(database_path.DATABASE_PATH_ENV, None)
        else:
            os.environ[database_path.DATABASE_PATH_ENV] = self.old_path
        for path in (
            self.database_file,
            Path(str(self.database_file) + "-wal"),
            Path(str(self.database_file) + "-shm"),
        ):
            if path.exists():
                path.unlink()

    def _insert_old_activity(self):
        start = (datetime.now() - timedelta(days=120)).replace(microsecond=0)
        end = start + timedelta(seconds=60)
        conn = database.get_connection()
        conn.execute(
            "INSERT INTO activity_log (process, window_title, start_time, end_time, duration_seconds) "
            "VALUES (?, ?, ?, ?, ?)",
            ("Code.exe", "sensitive title", start.isoformat(), end.isoformat(), 60),
        )
        conn.commit()
        conn.close()

    def test_api_adds_insights_without_removing_existing_fields_or_titles(self):
        self._insert_old_activity()
        response = self.client.get("/api/distraction-dna")

        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertIn("distraction", data)
        self.assertIn("focus", data)
        self.assertIn("trends", data)
        self.assertIn("application_usage", data)
        self.assertIn("session_comparison", data["focus"])
        self.assertNotIn("sensitive title", json.dumps(data))
        self.assertNotIn("window_title", json.dumps(data))

    def test_activity_delete_invalidates_cached_insights_immediately(self):
        self._insert_old_activity()
        before = self.client.get("/api/distraction-dna").get_json()
        self.assertTrue(before["application_usage"]["available"])

        deleted = self.client.post(
            "/api/privacy/activity/delete", json={"confirm": True}
        )
        self.assertEqual(deleted.status_code, 200)
        after = self.client.get("/api/distraction-dna").get_json()

        self.assertEqual(deleted.get_json()["user_sessions_preserved"], True)
        self.assertEqual(after["status"], "no_history")
        self.assertFalse(after["application_usage"]["available"])

    def test_retention_setting_invalidates_cached_insights_after_cleanup(self):
        self._insert_old_activity()
        self.assertTrue(
            self.client.get("/api/distraction-dna").get_json()[
                "application_usage"
            ]["available"]
        )

        response = self.client.post(
            "/api/privacy", json={"activity_retention_days": 30}
        )
        self.assertEqual(response.status_code, 200)
        after = self.client.get("/api/distraction-dna").get_json()

        self.assertEqual(after["status"], "no_history")
        self.assertFalse(after["application_usage"]["available"])

    def test_daily_retention_worker_invalidates_cache_after_deleting_records(self):
        self._insert_old_activity()
        self.assertTrue(
            self.client.get("/api/distraction-dna").get_json()[
                "application_usage"
            ]["available"]
        )

        class StopAfterOneCycle:
            def __init__(self):
                self.calls = 0

            def wait(self, _seconds):
                self.calls += 1
                return self.calls > 1

        self.main.run_retention_maintenance(StopAfterOneCycle())
        after = self.client.get("/api/distraction-dna").get_json()

        self.assertEqual(after["status"], "no_history")
        self.assertFalse(after["application_usage"]["available"])


if __name__ == "__main__":
    unittest.main()
