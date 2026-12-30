import os
from datetime import datetime, timedelta
from pathlib import Path
import time
import unittest
import uuid
from unittest.mock import patch

import baseline
import database
import database_path
from behavior_comparison import compare_behavior


def _activity(record_id, process="Code.exe", title="project", duration=60):
    numeric_duration = duration if isinstance(duration, int) else 60
    start = datetime.now().replace(microsecond=0) - timedelta(seconds=numeric_duration + record_id)
    end = start + timedelta(seconds=numeric_duration)
    return {
        "id": record_id,
        "process": process,
        "window_title": title,
        "start_time": start.isoformat(timespec="seconds"),
        "end_time": end.isoformat(timespec="seconds"),
        "duration_seconds": duration,
    }


class BaselineAvailabilityTests(unittest.TestCase):
    def test_empty_history_is_unavailable(self):
        with patch.object(baseline, "get_activity_history", return_value=[]):
            result = baseline.calculate_baseline()
        self.assertFalse(result["data_available"])
        self.assertEqual(result["activity_records"], 0)

    def test_only_zero_invalid_or_stale_rows_do_not_create_baseline(self):
        records = [
            _activity(1, duration=0),
            _activity(2, duration=-1),
            _activity(3, duration="invalid"),
            _activity(4, duration=4 * 60 * 60 + 1),
        ]
        with patch.object(baseline, "get_activity_history", return_value=records):
            result = baseline.calculate_baseline()
        self.assertFalse(result["data_available"])
        self.assertEqual(result["total_sessions"], 0)
        self.assertEqual(result["activity_records"], len(records))

    def test_valid_observations_create_baseline_and_unavailable_baseline_stays_unavailable(self):
        with patch.object(
            baseline,
            "get_activity_history",
            return_value=[_activity(index) for index in range(1, 4)],
        ):
            result = baseline.calculate_baseline()
        self.assertTrue(result["data_available"])
        self.assertGreater(result["total_sessions"], 0)

        comparison = compare_behavior(
            current_state="focused",
            current_duration=300,
            current_idle_seconds=0,
            current_app_switches=0,
            baseline={"data_available": False, "average_focus_session": 0},
        )
        self.assertFalse(comparison["baseline_available"])
        self.assertEqual(comparison["focus_session_comparison"], "unknown")
        self.assertEqual(comparison["summary"], "Not enough personal data yet.")


class DailyStatsAvailabilityTests(unittest.TestCase):
    def setUp(self):
        self.database_file = Path(__file__).resolve().parent / f".phase19-{uuid.uuid4().hex}.db"
        self.old_path = os.environ.get(database_path.DATABASE_PATH_ENV)
        os.environ[database_path.DATABASE_PATH_ENV] = str(self.database_file)
        database.init_database()

    def tearDown(self):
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

    def _insert(self, process, title, duration, end_time="closed"):
        now = datetime.now().replace(microsecond=0)
        start = now - timedelta(seconds=max(1, abs(duration) if isinstance(duration, int) else 1))
        end = None if end_time is None else now.isoformat(timespec="seconds")
        conn = database.get_connection()
        try:
            conn.execute(
                "INSERT INTO activity_log "
                "(process, window_title, start_time, end_time, duration_seconds) "
                "VALUES (?, ?, ?, ?, ?)",
                (process, title, start.isoformat(timespec="seconds"), end, duration),
            )
            conn.commit()
        finally:
            conn.close()

    def test_no_rows_and_only_invalid_or_zero_rows_are_unavailable(self):
        empty = database.get_today_stats()
        self.assertFalse(empty["available"])
        self.assertEqual(empty["observed_record_count"], 0)

        for duration in (0, -3, 4 * 60 * 60 + 1):
            self._insert("Code.exe", "project", duration)
        invalid = database.get_today_stats()
        self.assertFalse(invalid["available"])
        self.assertEqual(invalid["focus_seconds"], 0)
        self.assertFalse(invalid["focus_share_available"])

    def test_valid_zero_distraction_is_measured_and_classified_time_has_share(self):
        self._insert("Code.exe", "project", 120)
        focused = database.get_today_stats()
        self.assertTrue(focused["available"])
        self.assertEqual(focused["distraction_count"], 0)
        self.assertEqual(focused["focus_seconds"], 120)
        self.assertTrue(focused["focus_share_available"])

        self._insert("chrome.exe", "YouTube", 60)
        mixed = database.get_today_stats()
        self.assertTrue(mixed["available"])
        self.assertEqual(mixed["observed_record_count"], 2)
        self.assertEqual(mixed["focus_seconds"], 120)
        self.assertEqual(mixed["distraction_seconds"], 60)
        self.assertEqual(mixed["distraction_count"], 1)
        self.assertEqual(mixed["classified_activity_seconds"], 180)
        self.assertTrue(mixed["focus_share_available"])

    def test_valid_neutral_observation_does_not_fabricate_focus_share(self):
        self._insert("unknown.exe", "private app", 30)
        stats = database.get_today_stats()
        self.assertTrue(stats["available"])
        self.assertEqual(stats["focus_seconds"], 0)
        self.assertEqual(stats["distraction_seconds"], 0)
        self.assertFalse(stats["focus_share_available"])

    def test_today_stats_route_keeps_existing_fields_and_adds_availability(self):
        import main

        response = main.app.test_client().get("/api/today-stats")
        data = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertTrue({
            "focus_seconds", "distraction_seconds", "distraction_count",
        }.issubset(data))
        self.assertFalse(data["available"])
        self.assertEqual(data["observed_record_count"], 0)


class BehaviorComparisonFreshnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import main
        cls.main = main

    def _request(self, behavior, monitoring_enabled):
        main = self.main
        with patch.object(main, "get_current_behavior", return_value=behavior), \
             patch.object(main, "get_cached_baseline", return_value={
                 "data_available": True,
                 "average_focus_session": 120,
                 "switch_behavior": {"average_switches_per_minute": 0.1},
             }), \
             patch.object(main, "_monitoring_enabled", monitoring_enabled):
            return main.app.test_client().get("/api/behavior-comparison")

    def test_fresh_behavior_is_compared(self):
        behavior = {
            "status": "active", "focus_state": "focused", "session_duration": 180,
            "idle_seconds": 0, "app_switch_count": 0, "updated_at": time.time(),
        }
        response = self._request(behavior, True)
        comparison = response.get_json()["comparison"]
        self.assertEqual(response.status_code, 200)
        self.assertTrue(comparison["current_data_available"])
        self.assertEqual(comparison["current_data_status"], "available")

    def test_paused_stale_and_unavailable_behavior_do_not_compare_cached_values(self):
        for initial_status, monitoring, expected in (
            ("paused", False, "paused"),
            ("active", True, "stale"),
            ("starting", True, "unavailable"),
        ):
            behavior = {
                "status": initial_status, "focus_state": "distracted",
                "session_duration": 900, "idle_seconds": 800,
                "app_switch_count": 15,
            }
            if initial_status == "active":
                behavior["updated_at"] = time.time() - 10
            response = self._request(behavior, monitoring)
            data = response.get_json()
            comparison = data["comparison"]
            with self.subTest(status=expected):
                self.assertEqual(data["current_behavior"]["status"], expected)
                self.assertFalse(comparison["current_data_available"])
                self.assertEqual(comparison["current_data_status"], expected)
                self.assertTrue(comparison["baseline_available"])
                self.assertEqual(comparison["focus_session_comparison"], "unknown")
                self.assertEqual(comparison["deviations"], [])
                self.assertIn(expected, comparison["summary"])


if __name__ == "__main__":
    unittest.main()
