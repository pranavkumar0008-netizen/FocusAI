from datetime import datetime, timedelta
from pathlib import Path
import os
import unittest
import uuid
from unittest.mock import patch

import database
import database_path


class ControlledDateTime(datetime):
    current = datetime(2026, 10, 20, 10, 0, 0)

    @classmethod
    def now(cls, tz=None):
        if tz is not None:
            return cls.current.replace(tzinfo=tz)
        return cls.current


class UserSessionLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.database_file = (
            Path(__file__).resolve().parent
            / f".phase17-{uuid.uuid4().hex}.db"
        )
        self.previous_path = os.environ.get(database_path.DATABASE_PATH_ENV)
        os.environ[database_path.DATABASE_PATH_ENV] = str(self.database_file)
        database.init_database()
        self.clock_patch = patch.object(database, "datetime", ControlledDateTime)
        self.clock_patch.start()
        ControlledDateTime.current = datetime(2026, 10, 20, 10, 0, 0)

    def tearDown(self):
        self.clock_patch.stop()
        if self.previous_path is None:
            os.environ.pop(database_path.DATABASE_PATH_ENV, None)
        else:
            os.environ[database_path.DATABASE_PATH_ENV] = self.previous_path
        for candidate in (
            self.database_file,
            Path(str(self.database_file) + "-wal"),
            Path(str(self.database_file) + "-shm"),
        ):
            if candidate.exists():
                candidate.unlink()

    def _rows(self):
        conn = database.get_connection()
        try:
            return conn.execute(
                "SELECT * FROM user_sessions ORDER BY id"
            ).fetchall()
        finally:
            conn.close()

    def test_start_is_persisted_and_duplicate_active_start_is_rejected(self):
        first = database.start_user_session("focus", 25 * 60)
        duplicate = database.start_user_session("break", 5 * 60)

        self.assertIsNotNone(first)
        self.assertEqual(first["status"], "active")
        self.assertEqual(first["planned_duration_seconds"], 1500)
        self.assertIsNone(duplicate)
        self.assertEqual(len(self._rows()), 1)

    def test_early_end_is_distinct_and_repeated_end_does_not_duplicate_or_complete(self):
        session = database.start_user_session("focus", 1500)
        ControlledDateTime.current += timedelta(seconds=437)

        ended = database.end_user_session()
        repeated_end = database.end_user_session()
        summary = database.get_user_focus_summary()

        self.assertEqual(ended["id"], session["id"])
        self.assertEqual(ended["status"], "ended_early")
        self.assertEqual(ended["actual_duration_seconds"], 437)
        self.assertIsNone(repeated_end)
        self.assertEqual(summary["completed_count"], 0)
        self.assertEqual(summary["ended_early_count"], 1)
        self.assertEqual(len(self._rows()), 1)

    def test_natural_expiry_completes_once_with_planned_duration(self):
        session = database.start_user_session("focus", 1500)
        ControlledDateTime.current += timedelta(seconds=1505)

        self.assertIsNone(database.get_active_user_session())
        self.assertIsNone(database.end_user_session())
        row = self._rows()[0]
        summary = database.get_user_focus_summary()

        self.assertEqual(row["id"], session["id"])
        self.assertEqual(row["status"], "completed")
        self.assertEqual(row["actual_duration_seconds"], 1500)
        self.assertEqual(row["finished_at"], row["ends_at"])
        self.assertEqual(summary["completed_count"], 1)
        self.assertEqual(summary["ended_early_count"], 0)
        self.assertEqual(len(self._rows()), 1)

    def test_break_timer_completes_without_counting_as_a_focus_session(self):
        session = database.start_user_session("break", 5 * 60)
        ControlledDateTime.current += timedelta(minutes=5)

        self.assertIsNone(database.get_active_user_session())
        row = self._rows()[0]
        summary = database.get_user_focus_summary()

        self.assertEqual(row["id"], session["id"])
        self.assertEqual(row["session_type"], "break")
        self.assertEqual(row["status"], "completed")
        self.assertEqual(row["actual_duration_seconds"], 300)
        self.assertEqual(summary["completed_count"], 0)
        self.assertEqual(len(self._rows()), 1)

    def test_session_state_restores_from_sqlite_and_elapsed_time_keeps_running(self):
        session = database.start_user_session("focus", 1500)
        started_at = session["started_at"]
        ends_at = session["ends_at"]

        # Monitoring preferences can pause/resume collection independently;
        # the manual session timer remains anchored to its persisted timestamps.
        database.update_privacy_preferences(monitoring_enabled=False)
        ControlledDateTime.current += timedelta(minutes=4)
        database.update_privacy_preferences(monitoring_enabled=True)
        restored = database.get_active_user_session()

        self.assertEqual(restored["id"], session["id"])
        self.assertEqual(restored["started_at"], started_at)
        self.assertEqual(restored["ends_at"], ends_at)
        self.assertEqual(
            (ControlledDateTime.current
             - datetime.fromisoformat(restored["started_at"])).total_seconds(),
            240,
        )
        self.assertEqual(len(self._rows()), 1)


if __name__ == "__main__":
    unittest.main()
