import importlib
from datetime import datetime, timedelta
from pathlib import Path
import os
import sqlite3
import sys
import types
import unittest
import uuid
from unittest.mock import patch

import database_path


class ActivityRecordIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.database_file = (
            Path(__file__).resolve().parent
            / f".activity-integrity-{uuid.uuid4().hex}.db"
        )
        self.previous_database_path = os.environ.get(database_path.DATABASE_PATH_ENV)
        os.environ[database_path.DATABASE_PATH_ENV] = str(self.database_file)
        self.database = importlib.import_module("database")
        self.database.init_database()
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        if self.previous_database_path is None:
            os.environ.pop(database_path.DATABASE_PATH_ENV, None)
        else:
            os.environ[database_path.DATABASE_PATH_ENV] = self.previous_database_path
        for candidate in (
            self.database_file,
            Path(str(self.database_file) + "-wal"),
            Path(str(self.database_file) + "-shm"),
        ):
            if candidate.exists():
                candidate.unlink()

    def _activity_rows(self):
        connection = self.database.get_connection()
        try:
            return connection.execute(
                "SELECT id, process, start_time, end_time, duration_seconds "
                "FROM activity_log ORDER BY id"
            ).fetchall()
        finally:
            connection.close()

    def _insert_open_activity(self, started_at, duration_seconds=0):
        connection = self.database.get_connection()
        try:
            cursor = connection.execute(
                "INSERT INTO activity_log "
                "(process, window_title, start_time, end_time, duration_seconds) "
                "VALUES (?, ?, ?, NULL, ?)",
                ("ObservedApp.exe", "test fixture", started_at.isoformat(), duration_seconds),
            )
            connection.commit()
            return cursor.lastrowid
        finally:
            connection.close()

    def test_normal_activity_transition_uses_elapsed_observation_time(self):
        base = datetime(2026, 1, 2, 12, 0, 0)

        class ControlledDateTime(datetime):
            current = base

            @classmethod
            def now(cls, tz=None):
                return cls.current.replace(tzinfo=tz) if tz else cls.current

        with patch.object(self.database, "datetime", ControlledDateTime):
            self.database.log_activity("ObservedApp.exe", "fixture")
            ControlledDateTime.current += timedelta(seconds=12)
            self.database.log_activity("ObservedApp.exe", "fixture")
            ControlledDateTime.current += timedelta(seconds=9)
            self.database.log_activity("SecondApp.exe", "fixture")

        rows = self._activity_rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["duration_seconds"], 21)
        self.assertEqual(
            datetime.fromisoformat(rows[0]["end_time"])
            - datetime.fromisoformat(rows[0]["start_time"]),
            timedelta(seconds=21),
        )
        self.assertIsNone(rows[1]["end_time"])

    def test_startup_closes_orphan_at_last_persisted_observation(self):
        started = datetime(2026, 1, 2, 12, 0, 0)
        record_id = self._insert_open_activity(started, 37)
        startup = started + timedelta(hours=2)

        self.assertTrue(
            self.database.close_open_activity_at_last_observation(
                now=startup
            )
        )

        row = self._activity_rows()[0]
        self.assertEqual(row["id"], record_id)
        self.assertEqual(row["duration_seconds"], 37)
        self.assertEqual(
            datetime.fromisoformat(row["end_time"]),
            started + timedelta(seconds=37),
        )

        class StartupDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return startup.replace(tzinfo=tz) if tz else startup

        with patch.object(self.database, "datetime", StartupDateTime):
            self.database.log_activity("NewObservedApp.exe", "fixture")
        rows = self._activity_rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["process"], "NewObservedApp.exe")
        self.assertEqual(datetime.fromisoformat(rows[1]["start_time"]), startup)
        self.assertIsNone(rows[1]["end_time"])

    def test_startup_without_open_activity_is_safe_and_idempotent(self):
        self.assertFalse(self.database.close_open_activity_at_last_observation())
        started = datetime(2026, 1, 2, 12, 0, 0)
        self._insert_open_activity(started, 4)

        self.assertTrue(self.database.close_open_activity_at_last_observation())
        rows_before_retry = self._activity_rows()
        self.assertFalse(self.database.close_open_activity_at_last_observation())
        self.assertEqual(self._activity_rows(), rows_before_retry)
        self.assertEqual(len(self._activity_rows()), 1)

    def test_orphan_recovery_rejects_negative_or_future_measurements(self):
        started = datetime(2026, 1, 2, 12, 0, 0)
        negative_id = self._insert_open_activity(started, -1)
        with self.assertRaisesRegex(RuntimeError, "safely finalized"):
            self.database.close_open_activity_at_last_observation(
                now=started + timedelta(hours=1)
            )
        row = self._activity_rows()[0]
        self.assertEqual(row["id"], negative_id)
        self.assertIsNone(row["end_time"])
        self.assertEqual(row["duration_seconds"], -1)

        connection = self.database.get_connection()
        try:
            connection.execute("DELETE FROM activity_log WHERE id = ?", (negative_id,))
            connection.commit()
        finally:
            connection.close()
        future_id = self._insert_open_activity(started, 3601)
        with self.assertRaisesRegex(RuntimeError, "safely finalized"):
            self.database.close_open_activity_at_last_observation(
                now=started + timedelta(hours=1)
            )
        row = self._activity_rows()[0]
        self.assertEqual(row["id"], future_id)
        self.assertIsNone(row["end_time"])

    def test_orphan_recovery_leaves_invalid_timestamp_unmodified(self):
        connection = self.database.get_connection()
        try:
            cursor = connection.execute(
                "INSERT INTO activity_log "
                "(process, window_title, start_time, end_time, duration_seconds) "
                "VALUES (?, ?, ?, NULL, ?)",
                ("ObservedApp.exe", "fixture", "not-a-timestamp", 5),
            )
            connection.commit()
            record_id = cursor.lastrowid
        finally:
            connection.close()

        with self.assertRaisesRegex(RuntimeError, "safely finalized"):
            self.database.close_open_activity_at_last_observation(
                now=datetime(2026, 1, 2, 13, 0, 0)
            )
        row = self._activity_rows()[0]
        self.assertEqual(row["id"], record_id)
        self.assertEqual(row["start_time"], "not-a-timestamp")
        self.assertIsNone(row["end_time"])
        self.assertEqual(row["duration_seconds"], 5)

    def test_failed_foreground_lookup_does_not_create_activity_observation(self):
        main = importlib.import_module("main")
        started = datetime(2026, 1, 2, 12, 0, 0)
        record_id = self._insert_open_activity(started, 18)
        with patch.object(main, "get_latest_active_window", return_value={
            "title": "Unknown",
            "process": "Unknown",
            "available": False,
        }), patch.object(main, "log_activity") as log_activity, \
                patch.object(main, "close_open_activity_at_last_observation") as recover:
            main.collect_current_behavior()

        log_activity.assert_not_called()
        recover.assert_not_called()
        rows = self._activity_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], record_id)
        self.assertEqual(rows[0]["duration_seconds"], 18)
        self.assertIsNone(rows[0]["end_time"])
        with main.current_behavior_lock:
            self.assertEqual(main.current_behavior_cache["status"], "unavailable")
            self.assertIsNone(main.current_behavior_cache["focus_score"])

    def test_monitor_marks_failed_and_valid_window_lookups_explicitly(self):
        monitor = importlib.import_module("monitor")
        failed_gui = types.SimpleNamespace(GetForegroundWindow=lambda: 0)
        process_api = types.SimpleNamespace()
        with patch.dict(sys.modules, {
            "win32gui": failed_gui,
            "win32process": process_api,
        }):
            failed = monitor.get_active_window()
        self.assertFalse(failed["available"])

        valid_gui = types.SimpleNamespace(
            GetForegroundWindow=lambda: 7,
            GetWindowText=lambda _hwnd: "safe test title",
        )
        valid_process_api = types.SimpleNamespace(
            GetWindowThreadProcessId=lambda _hwnd: (1, 42),
        )
        process = types.SimpleNamespace(name=lambda: "ObservedApp.exe")
        with patch.dict(sys.modules, {
            "win32gui": valid_gui,
            "win32process": valid_process_api,
        }), patch.object(monitor.psutil, "Process", return_value=process):
            valid = monitor.get_active_window()

        self.assertTrue(valid["available"])
        self.assertEqual(valid["process"], "ObservedApp.exe")

    def test_collector_persists_a_valid_foreground_snapshot(self):
        main = importlib.import_module("main")
        base = datetime(2026, 1, 2, 12, 0, 0)

        class ControlledDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return base.replace(tzinfo=tz) if tz else base

        original_session_state = (
            main.behavior_session_start,
            main.behavior_session_state,
            main.behavior_session_switch_start,
        )
        main.behavior_session_start = None
        main.behavior_session_state = None
        main.behavior_session_switch_start = 0
        try:
            with patch.object(self.database, "datetime", ControlledDateTime), \
                    patch.multiple(
                        main,
                        get_latest_active_window=lambda: {
                            "title": "safe test title",
                            "process": "ObservedApp.exe",
                            "available": True,
                        },
                        get_live_browser_context=lambda _process: {"available": False},
                        classify_activity=lambda _process, _title: "focused",
                        analyze_behavior=lambda *_args: {"level": "none", "signals": 0},
                        start_new_session=lambda _state: None,
                        get_app_switch_count=lambda: 0,
                        get_input_counts=lambda: {
                            "keyboard_count": 0,
                            "mouse_count": 0,
                            "session_keyboard_count": 0,
                            "session_mouse_count": 0,
                        },
                        get_idle_seconds=lambda: 0,
                        calculate_features=lambda **_kwargs: {},
                        calculate_focus_score=lambda **_kwargs: 80,
                        generate_focus_reason=lambda **_kwargs: [],
                        get_cached_baseline=lambda: {"data_available": False},
                        calculate_distraction_intensity=lambda **_kwargs: {},
                        compare_behavior=lambda **_kwargs: {},
                        get_active_user_session=lambda: None,
                        get_user_focus_summary=lambda: None,
                        generate_ai_reasoning=lambda *_args, **_kwargs: {
                            "state": "focused",
                            "confidence": 1,
                            "confidence_level": "high",
                            "summary": "Test observation",
                            "reasons": [],
                            "signals": {},
                        },
                        observe_focus_session=lambda *_args, **_kwargs: None,
                    ):
                main.collect_current_behavior()
        finally:
            (
                main.behavior_session_start,
                main.behavior_session_state,
                main.behavior_session_switch_start,
            ) = original_session_state

        rows = self._activity_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["process"], "ObservedApp.exe")
        self.assertIsNone(rows[0]["end_time"])

    def test_duration_failure_leaves_record_unmodified(self):
        started = datetime(2026, 1, 2, 12, 0, 0).astimezone()
        record_id = self._insert_open_activity(started, 15)
        row_before = self._activity_rows()[0]

        self.assertFalse(
            self.database.close_open_activity(now=datetime(2026, 1, 2, 13, 0, 0))
        )

        row_after = self._activity_rows()[0]
        self.assertEqual(row_after["id"], record_id)
        self.assertIsNone(row_after["end_time"])
        self.assertEqual(row_after["duration_seconds"], row_before["duration_seconds"])

    def test_clean_pause_or_shutdown_closes_at_supplied_time(self):
        started = datetime(2026, 1, 2, 12, 0, 0)
        self._insert_open_activity(started, 0)
        stopped = started + timedelta(seconds=25)

        self.assertTrue(self.database.close_open_activity(now=stopped))

        row = self._activity_rows()[0]
        self.assertEqual(row["duration_seconds"], 25)
        self.assertEqual(datetime.fromisoformat(row["end_time"]), stopped)


if __name__ == "__main__":
    unittest.main()
