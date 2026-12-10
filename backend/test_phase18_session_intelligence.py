from datetime import datetime, timedelta
from pathlib import Path
import os
import sqlite3
import unittest
import uuid
from unittest.mock import patch

import database
import database_path
from intervention_engine import InterventionController


class ControlledDateTime(datetime):
    current = datetime(2026, 10, 20, 10, 0, 0)

    @classmethod
    def now(cls, tz=None):
        if tz is not None:
            return cls.current.replace(tzinfo=tz)
        return cls.current


class Phase18SessionMeasurementTests(unittest.TestCase):
    def setUp(self):
        self.database_file = (
            Path(__file__).resolve().parent
            / f".phase18-{uuid.uuid4().hex}.db"
        )
        self.previous_path = os.environ.get(database_path.DATABASE_PATH_ENV)
        os.environ[database_path.DATABASE_PATH_ENV] = str(self.database_file)
        self.addCleanup(self._restore_database_path)
        self.addCleanup(self._cleanup_database_files)
        database.init_database()
        self.clock_patch = patch.object(database, "datetime", ControlledDateTime)
        self.clock_patch.start()
        self.addCleanup(self.clock_patch.stop)
        ControlledDateTime.current = datetime(2026, 10, 20, 10, 0, 0)

    def _restore_database_path(self):
        if self.previous_path is None:
            os.environ.pop(database_path.DATABASE_PATH_ENV, None)
        else:
            os.environ[database_path.DATABASE_PATH_ENV] = self.previous_path

    def _cleanup_database_files(self):
        for path in (
            self.database_file,
            Path(str(self.database_file) + "-wal"),
            Path(str(self.database_file) + "-shm"),
        ):
            if path.exists():
                path.unlink()

    def _session_row(self, session_id):
        connection = database.get_connection()
        try:
            row = connection.execute(
                "SELECT * FROM user_sessions WHERE id = ?", (session_id,)
            ).fetchone()
            return dict(row) if row else None
        finally:
            connection.close()

    def _metrics(self, **overrides):
        metrics = {
            "session_id": 1,
            "status": "completed",
            "measurements_available": True,
            "observed_seconds": 120,
            "observation_coverage": 0.8,
            "metrics_complete": False,
            "focused_seconds": 120,
            "distracted_seconds": 0,
            "distraction_count": 0,
            "interruptions": 0,
            "switch_count": 0,
            "switch_count_complete": False,
        }
        metrics.update(overrides)
        return metrics

    def test_migration_is_idempotent_and_preserves_existing_session_rows(self):
        connection = sqlite3.connect(self.database_file)
        connection.execute("DROP TABLE user_sessions")
        connection.execute("""
            CREATE TABLE user_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_type TEXT NOT NULL,
                duration_seconds INTEGER NOT NULL,
                started_at TEXT NOT NULL,
                ends_at TEXT NOT NULL,
                finished_at TEXT,
                status TEXT NOT NULL,
                planned_duration_seconds INTEGER,
                actual_duration_seconds INTEGER
            )
        """)
        connection.execute("""
            INSERT INTO user_sessions
            (id, session_type, duration_seconds, started_at, ends_at,
             finished_at, status, planned_duration_seconds, actual_duration_seconds)
            VALUES (17, 'focus', 1500, '2026-01-01T10:00:00',
                    '2026-01-01T10:25:00', '2026-01-01T10:25:00',
                    'completed', 1500, 1500)
        """)
        connection.execute(
            "INSERT INTO activity_log (process, window_title, start_time, end_time, duration_seconds) "
            "VALUES ('editor.exe', 'Existing title', '2026-01-01T10:00:00', "
            "'2026-01-01T10:01:00', 60)"
        )
        connection.commit()
        connection.close()

        database.init_database()
        database.init_database()
        row = self._session_row(17)

        self.assertEqual(
            (row["id"], row["started_at"], row["ends_at"], row["finished_at"],
             row["status"], row["planned_duration_seconds"], row["actual_duration_seconds"]),
            (17, "2026-01-01T10:00:00", "2026-01-01T10:25:00",
             "2026-01-01T10:25:00", "completed", 1500, 1500),
        )
        self.assertIsNone(row["deep_focus_metrics_available"])
        self.assertIsNone(row["deep_focus_observation_coverage"])
        connection = database.get_connection()
        try:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM user_sessions"
            ).fetchone()[0], 1)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM activity_log"
            ).fetchone()[0], 1)
        finally:
            connection.close()

    def test_no_observations_are_saved_as_unavailable_null_measurements(self):
        session = database.start_user_session("focus", 1500)
        ControlledDateTime.current += timedelta(seconds=10)
        session = database.end_user_session()

        self.assertTrue(database.save_user_session_deep_focus_metrics(
            session["id"],
            self._metrics(
                session_id=session["id"],
                status="ended_early",
                measurements_available=False,
                observed_seconds=0,
                observation_coverage=0,
            ),
        ))
        row = self._session_row(session["id"])
        self.assertEqual(row["status"], "ended_early")
        self.assertEqual(row["deep_focus_metrics_available"], 0)
        for key in (
            "deep_focus_observed_seconds", "deep_focus_observation_coverage",
            "deep_focus_focused_seconds", "deep_focus_distracted_seconds",
            "deep_focus_distraction_count", "deep_focus_interruptions",
            "deep_focus_switch_count",
        ):
            self.assertIsNone(row[key], key)

    def test_measured_zero_events_are_distinct_from_unavailable_metrics(self):
        session = database.start_user_session("focus", 1500)
        ControlledDateTime.current += timedelta(seconds=60)
        session = database.end_user_session()
        metrics = self._metrics(session_id=session["id"], status="ended_early")

        self.assertTrue(database.save_user_session_deep_focus_metrics(session["id"], metrics))
        row = self._session_row(session["id"])
        self.assertEqual(row["deep_focus_metrics_available"], 1)
        self.assertEqual(row["deep_focus_observation_coverage"], 0.8)
        self.assertEqual(row["deep_focus_distraction_count"], 0)
        self.assertEqual(row["deep_focus_switch_count"], 0)
        self.assertEqual(row["deep_focus_focused_seconds"], 120)

    def test_partial_coverage_and_monitoring_gap_flags_are_preserved(self):
        session = database.start_user_session("focus", 1500)
        ControlledDateTime.current += timedelta(seconds=100)
        session = database.end_user_session()
        metrics = self._metrics(
            session_id=session["id"], status="ended_early",
            observation_coverage=0.25, observed_seconds=25,
            metrics_complete=False, switch_count_complete=False,
            switch_count=2,
        )
        self.assertTrue(database.save_user_session_deep_focus_metrics(session["id"], metrics))
        row = self._session_row(session["id"])
        self.assertEqual(row["deep_focus_observation_coverage"], 0.25)
        self.assertEqual(row["deep_focus_metrics_complete"], 0)
        self.assertEqual(row["deep_focus_switch_count"], 2)
        self.assertEqual(row["deep_focus_switch_count_complete"], 0)

    def test_tracker_excludes_time_across_monitoring_gaps_and_persists_partial_result(self):
        session = database.start_user_session("focus", 1500)
        controller = InterventionController()
        active = {**session, "status": "active"}
        start_time = ControlledDateTime.current
        controller.start(session, "focused", 80, 10, now=start_time)
        controller.observe(
            active, "focused", 80, 10,
            now=start_time + timedelta(seconds=2),
        )
        controller.observe(
            active, "distracted", 20, 12,
            now=start_time + timedelta(seconds=20),
        )
        ControlledDateTime.current += timedelta(seconds=20)
        ended = database.end_user_session()
        result = controller.finish(
            ended, "distracted", 20, 12,
            now=ControlledDateTime.current,
            observation_is_fresh=False,
        )

        self.assertEqual(result["observed_seconds"], 2)
        self.assertEqual(result["focused_seconds"], 2)
        self.assertEqual(result["distraction_count"], 0)
        self.assertLess(result["observation_coverage"], 1)
        self.assertFalse(result["metrics_complete"])
        self.assertTrue(database.save_user_session_deep_focus_metrics(ended["id"], result))
        stored = self._session_row(ended["id"])
        self.assertEqual(stored["deep_focus_observed_seconds"], 2)
        self.assertEqual(stored["deep_focus_observation_coverage"], result["observation_coverage"])

    def test_results_are_associated_once_with_their_own_finalized_session(self):
        first = database.start_user_session("focus", 1500)
        ControlledDateTime.current += timedelta(seconds=20)
        first = database.end_user_session()
        second = database.start_user_session("focus", 1500)
        ControlledDateTime.current += timedelta(seconds=20)
        second = database.end_user_session()

        self.assertTrue(database.save_user_session_deep_focus_metrics(
            first["id"], self._metrics(session_id=first["id"], status="ended_early", distraction_count=2)
        ))
        self.assertFalse(database.save_user_session_deep_focus_metrics(
            first["id"], self._metrics(session_id=first["id"], status="ended_early", distraction_count=9)
        ))
        self.assertTrue(database.save_user_session_deep_focus_metrics(
            second["id"], self._metrics(session_id=second["id"], status="ended_early", distraction_count=1)
        ))
        self.assertEqual(self._session_row(first["id"])["deep_focus_distraction_count"], 2)
        self.assertEqual(self._session_row(second["id"])["deep_focus_distraction_count"], 1)

    def test_natural_completion_and_early_end_keep_distinct_statuses(self):
        natural = database.start_user_session("focus", 1500)
        ControlledDateTime.current += timedelta(seconds=1501)
        self.assertIsNone(database.get_active_user_session())
        early = database.start_user_session("focus", 1500)
        ControlledDateTime.current += timedelta(seconds=30)
        early = database.end_user_session()

        self.assertEqual(self._session_row(natural["id"])["status"], "completed")
        self.assertEqual(self._session_row(early["id"])["status"], "ended_early")
        self.assertIsNone(self._session_row(natural["id"])["deep_focus_metrics_available"])
        self.assertIsNone(self._session_row(early["id"])["deep_focus_metrics_available"])

    def test_natural_tracker_completion_persists_partial_observations_once(self):
        session = database.start_user_session("focus", 60)
        active = {**session, "status": "active"}
        controller = InterventionController()
        start_time = ControlledDateTime.current
        controller.start(session, "focused", 85, 3, now=start_time)
        controller.observe(
            active, "focused", 85, 3,
            now=start_time + timedelta(seconds=1),
        )

        ControlledDateTime.current += timedelta(seconds=60)
        self.assertIsNone(database.get_active_user_session())
        result = controller.observe(
            None, "neutral", 0, 3,
            now=ControlledDateTime.current,
        )
        self.assertEqual(result["status"], "completed")
        self.assertTrue(result["completed"])
        self.assertEqual(result["actual_duration_seconds"], 60)
        self.assertTrue(result["measurements_available"])
        self.assertFalse(result["metrics_complete"])

        self.assertTrue(database.save_user_session_deep_focus_metrics(session["id"], result))
        self.assertFalse(database.save_user_session_deep_focus_metrics(session["id"], result))
        row = self._session_row(session["id"])
        self.assertEqual(row["status"], "completed")
        self.assertEqual(row["actual_duration_seconds"], 60)
        self.assertEqual(row["deep_focus_observed_seconds"], 1)

    def test_measurements_restore_after_new_controller_and_ack_does_not_delete_them(self):
        session = database.start_user_session("focus", 1500)
        ControlledDateTime.current += timedelta(seconds=60)
        session = database.end_user_session()
        controller = InterventionController()
        controller.start(session, "focused", 80, 4, now=ControlledDateTime.current)
        result = controller.finish(
            session, "focused", 80, 4, now=ControlledDateTime.current,
            observation_is_fresh=False,
        )
        # The direct end used a tracker that was not observed; preserve the
        # session lifecycle but mark measurement availability honestly.
        self.assertFalse(result["measurements_available"])
        database.save_user_session_deep_focus_metrics(session["id"], result)
        self.assertTrue(controller.acknowledge_result(result["result_id"]))

        restarted_controller = InterventionController()
        self.assertIsNone(restarted_controller.latest_result())
        restored = database.get_recent_user_focus_sessions(limit=5)
        self.assertEqual(restored[0]["id"], session["id"])
        self.assertEqual(restored[0]["deep_focus_metrics_available"], 0)

    def test_main_persists_only_final_tracker_results_through_existing_session_flow(self):
        import main

        session = database.start_user_session("focus", 1500)
        self.assertFalse(main.persist_deep_focus_result({
            "session_id": session["id"],
            "status": "active",
            "measurements_available": True,
            "observed_seconds": 10,
            "observation_coverage": 0.5,
        }))
        ControlledDateTime.current += timedelta(seconds=10)
        session = database.end_user_session()
        result = self._metrics(
            session_id=session["id"], status="ended_early",
        )
        self.assertTrue(main.persist_deep_focus_result(result))
        self.assertEqual(
            self._session_row(session["id"])["deep_focus_metrics_available"], 1
        )

    def test_existing_user_session_api_exposes_saved_measurements_additively(self):
        import main

        session = database.start_user_session("focus", 1500)
        ControlledDateTime.current += timedelta(seconds=10)
        session = database.end_user_session()
        self.assertTrue(database.save_user_session_deep_focus_metrics(
            session["id"],
            self._metrics(session_id=session["id"], status="ended_early"),
        ))

        response = main.app.test_client().get(
            "/api/user-session",
            headers={"Origin": "http://localhost:5173"},
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        restored = next(
            row for row in data["recent_focus_sessions"]
            if row["id"] == session["id"]
        )
        self.assertEqual(restored["deep_focus_metrics_available"], 1)
        self.assertEqual(restored["deep_focus_distraction_count"], 0)
        self.assertEqual(restored["deep_focus_observation_coverage"], 0.8)


if __name__ == "__main__":
    unittest.main()
