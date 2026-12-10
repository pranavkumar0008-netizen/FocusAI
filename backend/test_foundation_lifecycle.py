import importlib
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import sys
import threading
import unittest
import uuid
from unittest.mock import Mock, patch

import database_path


class DatabasePathTests(unittest.TestCase):
    def setUp(self):
        self.test_files = []
        self.previous_path = os.environ.get(database_path.DATABASE_PATH_ENV)
        os.environ[database_path.DATABASE_PATH_ENV] = str(
            self.new_test_path("isolated.db")
        )
        self.addCleanup(self._restore_database_override)
        self.addCleanup(self._cleanup_test_files)

    def new_test_path(self, suffix):
        path = Path(__file__).resolve().parent / f".phase12-{uuid.uuid4().hex}-{suffix}"
        self.test_files.append(path)
        return path

    def _cleanup_test_files(self):
        for path in self.test_files:
            for candidate in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm")):
                if candidate.exists():
                    candidate.unlink()

    def _restore_database_override(self):
        if self.previous_path is None:
            os.environ.pop(database_path.DATABASE_PATH_ENV, None)
        else:
            os.environ[database_path.DATABASE_PATH_ENV] = self.previous_path

    def test_explicit_database_path_is_absolute_and_creates_parent(self):
        path = database_path.resolve_database_path()
        self.assertTrue(path.is_absolute())
        self.assertTrue(path.parent.is_dir())
        self.assertTrue(path.name.endswith("isolated.db"))

    def test_same_default_database_path_from_different_working_directories(self):
        os.environ.pop(database_path.DATABASE_PATH_ENV, None)
        root = Path(__file__).resolve().parent
        filename = self.new_test_path("cwd.db").name
        first_dir = root
        second_dir = root.parent / "frontend"
        with patch.object(database_path, "app_data_directory", return_value=root), \
                patch.object(database_path, "DATABASE_FILENAME", filename), \
                patch.object(database_path, "legacy_database_candidates", return_value=[]):
            previous_cwd = Path.cwd()
            try:
                os.chdir(first_dir)
                first_path = database_path.resolve_database_path()
                os.chdir(second_dir)
                second_path = database_path.resolve_database_path()
            finally:
                os.chdir(previous_cwd)
        self.assertEqual(first_path, second_path)

    def test_migration_preserves_all_tables_and_records_and_creates_backup(self):
        os.environ.pop(database_path.DATABASE_PATH_ENV, None)
        root = Path(__file__).resolve().parent
        legacy_path = self.new_test_path("legacy.db")
        destination = self.new_test_path("migrated.db")
        with closing(sqlite3.connect(legacy_path)) as connection:
            connection.execute("CREATE TABLE activity_log (id INTEGER PRIMARY KEY, process TEXT)")
            connection.execute("INSERT INTO activity_log VALUES (1, 'editor.exe')")
            connection.execute("CREATE TABLE preserved_extra (value TEXT)")
            connection.execute("INSERT INTO preserved_extra VALUES ('keep')")
            connection.commit()

        with patch.object(database_path, "app_data_directory", return_value=root), \
                patch.object(database_path, "DATABASE_FILENAME", destination.name), \
                patch.object(database_path, "legacy_database_candidates", return_value=[legacy_path]):
            resolved = database_path.resolve_database_path()

        self.assertEqual(resolved, destination.resolve())
        with closing(sqlite3.connect(resolved)) as connection:
            self.assertEqual(connection.execute("SELECT process FROM activity_log").fetchone()[0], "editor.exe")
            self.assertEqual(connection.execute("SELECT value FROM preserved_extra").fetchone()[0], "keep")
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        backups = list(root.glob(f"{legacy_path.stem}.phase12-backup-*.db"))
        self.assertEqual(len(backups), 1)
        self.test_files.extend(backups)
        with closing(sqlite3.connect(backups[0])) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM activity_log").fetchone()[0], 1)
        self.assertTrue(legacy_path.exists())

    def test_existing_destination_is_never_overwritten(self):
        destination = Path(os.environ[database_path.DATABASE_PATH_ENV])
        self.test_files.append(destination)
        destination.write_bytes(b"existing destination")
        original = destination.read_bytes()
        with patch.object(database_path, "legacy_database_candidates", side_effect=AssertionError):
            self.assertEqual(database_path.resolve_database_path(), destination.resolve())
        self.assertEqual(destination.read_bytes(), original)

    def test_populated_legacy_candidates_are_not_guessed_between(self):
        os.environ.pop(database_path.DATABASE_PATH_ENV, None)
        root = Path(__file__).resolve().parent
        candidates = [self.new_test_path("one.db"), self.new_test_path("two.db")]
        for candidate in candidates:
            with closing(sqlite3.connect(candidate)) as connection:
                connection.execute("CREATE TABLE activity_log (id INTEGER)")
                connection.execute("INSERT INTO activity_log VALUES (1)")
                connection.commit()
        destination = self.new_test_path("not-created.db")
        with patch.object(database_path, "app_data_directory", return_value=root), \
                patch.object(database_path, "DATABASE_FILENAME", destination.name), \
                patch.object(database_path, "legacy_database_candidates", return_value=candidates):
            with self.assertRaises(database_path.DatabaseMigrationError):
                database_path.resolve_database_path()
        self.assertFalse(destination.exists())


class DatabaseMigrationTests(unittest.TestCase):
    def setUp(self):
        self.database_path = Path(__file__).resolve().parent / f".phase12-{uuid.uuid4().hex}-db.sqlite"
        self.previous_path = os.environ.get(database_path.DATABASE_PATH_ENV)
        os.environ[database_path.DATABASE_PATH_ENV] = str(
            self.database_path
        )
        self.addCleanup(self._restore_database_override)
        self.addCleanup(self._cleanup_test_database)

    def _cleanup_test_database(self):
        for path in (self.database_path, Path(str(self.database_path) + "-wal"), Path(str(self.database_path) + "-shm")):
            if path.exists():
                path.unlink()

    def _restore_database_override(self):
        if self.previous_path is None:
            os.environ.pop(database_path.DATABASE_PATH_ENV, None)
        else:
            os.environ[database_path.DATABASE_PATH_ENV] = self.previous_path

    def test_empty_initialization_and_repeated_migrations_preserve_rows(self):
        import database

        database.init_database()
        connection = database.get_connection()
        connection.execute(
            "INSERT INTO activity_log (process, window_title, start_time) VALUES (?, ?, ?)",
            ("editor.exe", "Editor", "2026-01-01T10:00:00"),
        )
        connection.execute(
            "INSERT INTO user_sessions (session_type, duration_seconds, started_at, ends_at, status) "
            "VALUES ('focus', 1500, '2026-01-01T10:00:00', '2026-01-01T10:25:00', 'completed')"
        )
        connection.commit()
        connection.close()

        database.init_database()
        database.init_database()

        connection = database.get_connection()
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM activity_log").fetchone()[0], 1)
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM user_sessions").fetchone()[0], 1)
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(user_sessions)").fetchall()
        }
        connection.close()
        self.assertIn("planned_duration_seconds", columns)
        self.assertIn("actual_duration_seconds", columns)


class ImportAndLifecycleTests(unittest.TestCase):
    def _import_main_without_startup(self):
        previous_main = sys.modules.pop("main", None)
        try:
            with patch.object(threading.Thread, "start", side_effect=AssertionError("thread started on import")), \
                    patch("database.init_database", side_effect=AssertionError("database initialized on import")):
                module = importlib.import_module("main")
            return module, previous_main
        except Exception:
            if previous_main is not None:
                sys.modules["main"] = previous_main
            raise

    def test_importing_backend_main_starts_no_threads_or_database(self):
        module, previous_main = self._import_main_without_startup()
        try:
            self.assertFalse(module._services_started)
            self.assertIsNone(module.app_monitor_thread)
            self.assertIsNone(module.behavior_collector_thread)
        finally:
            sys.modules.pop("main", None)
            if previous_main is not None:
                sys.modules["main"] = previous_main

    def test_service_start_is_once_and_shutdown_stops_workers(self):
        import main

        entered = [threading.Event(), threading.Event()]

        def wait_for_shutdown(index):
            def worker(stop_event):
                entered[index].set()
                stop_event.wait(2)
            return worker

        startup_order = []
        with patch.object(main, "init_database") as init_db, \
                patch.object(main, "get_privacy_preferences", return_value={
                    "monitoring_enabled": True,
                    "activity_retention_days": 90,
                }), \
                patch.object(main, "cleanup_expired_activity"), \
                patch.object(main, "close_open_activity_at_last_observation", side_effect=lambda: startup_order.append("recover")) as recover_open, \
                patch.object(main, "start_input_tracking", side_effect=lambda: startup_order.append("inputs")) as start_inputs, \
                patch.object(main, "stop_input_tracking") as stop_inputs, \
                patch.object(main, "close_open_activity"), \
                patch.object(main, "start_app_monitoring", side_effect=wait_for_shutdown(0)), \
                patch.object(main, "start_behavior_collector", side_effect=wait_for_shutdown(1)):
            self.assertTrue(main.start_app_services())
            self.assertFalse(main.start_app_services())
            self.assertTrue(all(event.wait(1) for event in entered))
            init_db.assert_called_once_with()
            recover_open.assert_called_once_with()
            start_inputs.assert_called_once_with()
            self.assertEqual(startup_order, ["recover", "inputs"])
            main.shutdown_app_services()
            stop_inputs.assert_called_once_with()
            self.assertFalse(main._services_started)
            self.assertIsNone(main.app_monitor_thread)

    def test_monitor_and_collector_return_when_stop_is_already_requested(self):
        import main
        import monitor

        stop_event = threading.Event()
        stop_event.set()
        with patch.object(monitor, "get_active_window") as get_window, \
                patch.object(main, "collect_current_behavior") as collect:
            monitor.start_app_monitoring(stop_event)
            main.start_behavior_collector(stop_event)
        get_window.assert_not_called()
        collect.assert_not_called()

    def test_slow_worker_shutdown_does_not_allow_duplicate_restart(self):
        import main

        release_workers = threading.Event()
        workers_entered = [threading.Event(), threading.Event()]

        def wait_until_released(index):
            def worker(_stop_event):
                workers_entered[index].set()
                release_workers.wait(2)
            return worker

        with patch.object(main, "init_database"), \
                patch.object(main, "get_privacy_preferences", return_value={
                    "monitoring_enabled": True,
                    "activity_retention_days": 90,
                }), \
                patch.object(main, "cleanup_expired_activity"), \
                patch.object(main, "close_open_activity_at_last_observation"), \
                patch.object(main, "start_input_tracking"), \
                patch.object(main, "stop_input_tracking"), \
                patch.object(main, "close_open_activity"), \
                patch.object(main, "start_app_monitoring", side_effect=wait_until_released(0)), \
                patch.object(main, "start_behavior_collector", side_effect=wait_until_released(1)):
            try:
                self.assertTrue(main.start_app_services())
                self.assertTrue(all(event.wait(1) for event in workers_entered))
                main.shutdown_app_services(join_timeout=0.01)
                self.assertTrue(main._services_started)
                self.assertFalse(main.start_app_services())
            finally:
                release_workers.set()
                main.shutdown_app_services(join_timeout=1)
            self.assertFalse(main._services_started)

    def test_notification_worker_is_signaled_and_joined_on_shutdown(self):
        import desktop_notifications

        entered = threading.Event()

        def wait_for_shutdown(stop_event):
            entered.set()
            stop_event.wait(2)

        with patch.object(desktop_notifications.os, "name", "nt"), \
                patch.object(desktop_notifications, "_display_windows_balloon", side_effect=wait_for_shutdown):
            self.assertTrue(desktop_notifications.show_distraction_notification())
            self.assertTrue(entered.wait(1))
            desktop_notifications.shutdown_notifications(join_timeout=1)

        with desktop_notifications._notification_lock:
            self.assertFalse(
                any(worker.is_alive() for worker in desktop_notifications._notification_workers)
            )

    def test_input_tracker_start_is_idempotent_and_stop_joins_listeners(self):
        import input_tracker

        keyboard_listener = Mock()
        mouse_listener = Mock()
        keyboard_listener.is_alive.return_value = True
        mouse_listener.is_alive.return_value = True
        input_tracker._listeners = None
        with patch.object(input_tracker.keyboard, "Listener", return_value=keyboard_listener) as keyboard_factory, \
                patch.object(input_tracker.mouse, "Listener", return_value=mouse_listener) as mouse_factory:
            first = input_tracker.start_input_tracking()
            second = input_tracker.start_input_tracking()
            self.assertIs(first, second)
            keyboard_factory.assert_called_once()
            mouse_factory.assert_called_once()
            input_tracker.stop_input_tracking(join_timeout=0.1)
        keyboard_listener.stop.assert_called_once()
        mouse_listener.stop.assert_called_once()
        keyboard_listener.join.assert_called_once_with(timeout=0.1)
        mouse_listener.join.assert_called_once_with(timeout=0.1)


if __name__ == "__main__":
    unittest.main()
