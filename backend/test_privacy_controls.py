import os
from pathlib import Path
import threading
import time
import unittest
from datetime import datetime, timedelta
import uuid
from unittest.mock import patch

import database
import database_path


class PrivacyDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.database_file = Path(__file__).resolve().parent / f".phase13-{uuid.uuid4().hex}.db"
        self.old_path = os.environ.get(database_path.DATABASE_PATH_ENV)
        os.environ[database_path.DATABASE_PATH_ENV] = str(self.database_file)
        database.init_database()

    def tearDown(self):
        if self.old_path is None:
            os.environ.pop(database_path.DATABASE_PATH_ENV, None)
        else:
            os.environ[database_path.DATABASE_PATH_ENV] = self.old_path
        for path in (self.database_file, Path(str(self.database_file) + "-wal"), Path(str(self.database_file) + "-shm")):
            if path.exists(): path.unlink()

    def test_first_run_preferences_are_paused_and_persist(self):
        preferences = database.get_privacy_preferences()
        self.assertFalse(preferences["monitoring_enabled"])
        self.assertEqual(preferences["activity_retention_days"], 90)
        self.assertEqual(preferences["default_focus_duration_minutes"], 25)

        database.update_privacy_preferences(
            monitoring_enabled=True,
            activity_retention_days=30,
            default_focus_duration_minutes=45,
        )
        # Reinitialization simulates another backend process using the same DB.
        database.init_database()
        self.assertEqual(database.get_privacy_preferences(), {
            "monitoring_enabled": True,
            "activity_retention_days": 30,
            "default_focus_duration_minutes": 45,
        })

    def test_retention_removes_only_old_closed_activity(self):
        now = datetime(2026, 10, 20, 12, 0, 0)
        old = (now - timedelta(days=100)).isoformat(timespec="seconds")
        recent = (now - timedelta(days=2)).isoformat(timespec="seconds")
        conn = database.get_connection()
        conn.execute(
            "INSERT INTO activity_log (process, window_title, start_time, end_time, duration_seconds) "
            "VALUES ('old.exe', 'private title', ?, ?, 4)", (old, old),
        )
        conn.execute(
            "INSERT INTO activity_log (process, window_title, start_time, end_time, duration_seconds) "
            "VALUES ('recent.exe', 'private title', ?, ?, 4)", (recent, recent),
        )
        conn.execute(
            "INSERT INTO activity_log (process, window_title, start_time, end_time, duration_seconds) "
            "VALUES ('open.exe', 'private title', ?, NULL, 0)", (old,),
        )
        conn.commit()
        conn.close()

        self.assertEqual(database.cleanup_expired_activity(90, now=now), 1)
        conn = database.get_connection()
        remaining = conn.execute("SELECT process FROM activity_log ORDER BY id").fetchall()
        conn.close()
        self.assertEqual([row[0] for row in remaining], ["recent.exe", "open.exe"])

    def test_activity_deletion_preserves_user_sessions(self):
        conn = database.get_connection()
        conn.execute(
            "INSERT INTO activity_log (process, start_time) VALUES ('editor.exe', '2026-01-01T10:00:00')"
        )
        conn.execute(
            "INSERT INTO user_sessions (session_type, duration_seconds, started_at, ends_at, status) "
            "VALUES ('focus', 1500, '2026-01-01T10:00:00', '2026-01-01T10:25:00', 'completed')"
        )
        conn.commit()
        conn.close()

        self.assertEqual(database.delete_activity_history(), 1)
        conn = database.get_connection()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM activity_log").fetchone()[0], 0)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM user_sessions").fetchone()[0], 1)
        conn.close()


class PrivacyApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import main
        cls.main = main

    def setUp(self):
        self.old_path = os.environ.get(database_path.DATABASE_PATH_ENV)
        self.database_file = Path(__file__).resolve().parent / f".phase13-{uuid.uuid4().hex}.db"
        os.environ[database_path.DATABASE_PATH_ENV] = str(self.database_file)
        database.init_database()
        self.client = self.main.app.test_client()
        self.host = "http://127.0.0.1:5000"

    def tearDown(self):
        if self.old_path is None:
            os.environ.pop(database_path.DATABASE_PATH_ENV, None)
        else:
            os.environ[database_path.DATABASE_PATH_ENV] = self.old_path
        for path in (self.database_file, Path(str(self.database_file) + "-wal"), Path(str(self.database_file) + "-shm")):
            if path.exists(): path.unlink()

    def test_allowed_frontend_origin_and_rejected_untrusted_origin(self):
        allowed = self.client.get(
            "/api/privacy", base_url=self.host,
            headers={"Origin": "http://127.0.0.1:5173"},
        )
        rejected = self.client.get(
            "/api/privacy", base_url=self.host,
            headers={"Origin": "https://untrusted.example"},
        )
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(rejected.status_code, 403)

    def test_paused_snapshot_is_not_considered_fresh_for_reasoning(self):
        old_enabled = self.main._monitoring_enabled
        self.main._monitoring_enabled = False
        try:
            self.assertFalse(self.main.is_current_behavior_fresh({
                "status": "active",
                "updated_at": time.time(),
            }))
            self.assertFalse(self.main.is_current_behavior_fresh({
                "status": "paused",
                "updated_at": time.time(),
            }))
        finally:
            self.main._monitoring_enabled = old_enabled

    def test_state_changing_api_rejects_untrusted_origin_and_non_json(self):
        rejected_origin = self.client.post(
            "/api/monitoring", base_url=self.host,
            headers={"Origin": "https://untrusted.example", "Content-Type": "application/json"},
            json={"enabled": True},
        )
        rejected_content_type = self.client.post(
            "/api/monitoring", base_url=self.host,
            headers={"Origin": "http://127.0.0.1:5173"},
            data="enabled=true",
        )
        self.assertEqual(rejected_origin.status_code, 403)
        self.assertEqual(rejected_content_type.status_code, 415)
        self.assertFalse(database.get_privacy_preferences()["monitoring_enabled"])

    def test_extension_origin_cannot_change_non_extension_api_state(self):
        extension_origin = "chrome-extension://" + "a" * 32
        response = self.client.post(
            "/api/user-session/end", base_url=self.host,
            headers={"Origin": extension_origin, "Content-Type": "application/json"},
            json={},
        )
        self.assertEqual(response.status_code, 403)

    def test_historical_activity_api_omits_window_titles(self):
        conn = database.get_connection()
        conn.execute(
            "INSERT INTO activity_log (process, window_title, start_time) "
            "VALUES ('editor.exe', 'sensitive document title', '2026-01-01T10:00:00')"
        )
        conn.commit()
        conn.close()
        response = self.client.get("/api/history", base_url=self.host)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("window_title", response.get_data(as_text=True))
        self.assertNotIn("sensitive document title", response.get_data(as_text=True))

    def test_confirmed_activity_deletion_leaves_sessions(self):
        conn = database.get_connection()
        conn.execute(
            "INSERT INTO activity_log (process, start_time) VALUES ('editor.exe', '2026-01-01T10:00:00')"
        )
        conn.execute(
            "INSERT INTO user_sessions (session_type, duration_seconds, started_at, ends_at, status) "
            "VALUES ('focus', 1500, '2026-01-01T10:00:00', '2026-01-01T10:25:00', 'completed')"
        )
        conn.commit()
        conn.close()
        headers = {"Origin": "http://127.0.0.1:5173"}
        denied = self.client.post(
            "/api/privacy/activity/delete", base_url=self.host,
            headers=headers, json={"confirm": False},
        )
        accepted = self.client.post(
            "/api/privacy/activity/delete", base_url=self.host,
            headers=headers, json={"confirm": True},
        )
        self.assertEqual(denied.status_code, 400)
        self.assertEqual(accepted.status_code, 200)
        self.assertTrue(accepted.json["user_sessions_preserved"])
        conn = database.get_connection()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM activity_log").fetchone()[0], 0)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM user_sessions").fetchone()[0], 1)
        conn.close()


class MonitoringLifecycleTests(unittest.TestCase):
    def test_services_start_paused_without_starting_collectors_or_input_hooks(self):
        import main

        old = (
            main._services_started,
            main._services_stop_event,
            main._service_threads,
            main.app_monitor_thread,
            main.behavior_collector_thread,
            main._monitoring_enabled,
        )
        main._services_started = False
        main._services_stop_event = None
        main._service_threads = []
        main.app_monitor_thread = None
        main.behavior_collector_thread = None
        main._monitoring_enabled = False
        try:
            with patch.object(main, "init_database"), \
                    patch.object(main, "get_privacy_preferences", return_value={
                        "monitoring_enabled": False,
                        "activity_retention_days": 90,
                    }), \
                    patch.object(main, "cleanup_expired_activity"), \
                    patch.object(main, "start_input_tracking") as start_inputs, \
                    patch.object(main, "start_app_monitoring") as start_monitor, \
                    patch.object(main, "start_behavior_collector") as start_collector:
                self.assertTrue(main.start_app_services())
                self.assertFalse(main._monitoring_enabled)
                self.assertEqual(main._service_threads, [])
                self.assertTrue(main._retention_thread.is_alive())
                start_inputs.assert_not_called()
                start_monitor.assert_not_called()
                start_collector.assert_not_called()
                main.shutdown_app_services()
                self.assertIsNone(main._retention_thread)
        finally:
            main._services_started = old[0]
            main._services_stop_event = old[1]
            main._service_threads = old[2]
            main.app_monitor_thread = old[3]
            main.behavior_collector_thread = old[4]
            main._monitoring_enabled = old[5]

    def test_paused_interval_is_not_added_to_deep_focus_observation(self):
        from intervention_engine import InterventionController

        controller = InterventionController()
        start = datetime(2026, 10, 20, 10, 0, 0)
        session = {
            "id": 42,
            "session_type": "focus",
            "status": "active",
            "started_at": start.isoformat(),
            "ends_at": (start + timedelta(minutes=25)).isoformat(),
            "planned_duration_seconds": 1500,
        }
        controller.start(session, "focused", 80, 5, now=start)
        ended = {**session, "status": "ended_early", "actual_duration_seconds": 600}
        result = controller.finish(
            ended, "neutral", 0, 5,
            now=start + timedelta(minutes=10),
            observation_is_fresh=False,
        )
        self.assertEqual(result["actual_duration_seconds"], 600)
        self.assertEqual(result["observed_seconds"], 0)
        self.assertEqual(result["observation_coverage"], 0)

    def test_repeated_resume_does_not_create_duplicate_workers_and_pause_stops(self):
        import main

        old = (
            main._services_started,
            main._services_stop_event,
            main._service_threads,
            main.app_monitor_thread,
            main.behavior_collector_thread,
            main._monitoring_enabled,
        )
        main._services_started = False
        main._services_stop_event = None
        main._service_threads = []
        main.app_monitor_thread = None
        main.behavior_collector_thread = None
        main._monitoring_enabled = False
        entered = [threading.Event(), threading.Event()]

        def worker(index):
            def run(stop_event):
                entered[index].set()
                stop_event.wait(2)
            return run

        try:
            with patch.object(main, "init_database"), \
                    patch.object(main, "get_privacy_preferences", return_value={
                        "monitoring_enabled": False,
                        "activity_retention_days": 90,
                    }), \
                    patch.object(main, "cleanup_expired_activity"), \
                    patch.object(main, "close_open_activity_at_last_observation"), \
                    patch.object(main, "update_privacy_preferences", side_effect=lambda **kwargs: {
                        "monitoring_enabled": kwargs.get("monitoring_enabled", True),
                        "activity_retention_days": 90,
                    }), \
                    patch.object(main, "start_input_tracking") as start_inputs, \
                    patch.object(main, "stop_input_tracking") as stop_inputs, \
                    patch.object(main, "close_open_activity"), \
                    patch.object(main, "start_app_monitoring", side_effect=worker(0)) as monitor, \
                    patch.object(main, "start_behavior_collector", side_effect=worker(1)) as collector:
                self.assertTrue(main.start_app_services())
                main.set_monitoring_enabled(True)
                self.assertTrue(all(event.wait(1) for event in entered))
                main.set_monitoring_enabled(True)
                self.assertEqual(monitor.call_count, 1)
                self.assertEqual(collector.call_count, 1)
                self.assertEqual(start_inputs.call_count, 1)
                main.set_monitoring_enabled(False)
                self.assertFalse(main._monitoring_enabled)
                self.assertEqual(stop_inputs.call_count, 1)
                self.assertEqual(main._service_threads, [])
                main.shutdown_app_services()
        finally:
            main._services_started = old[0]
            main._services_stop_event = old[1]
            main._service_threads = old[2]
            main.app_monitor_thread = old[3]
            main.behavior_collector_thread = old[4]
            main._monitoring_enabled = old[5]


if __name__ == "__main__":
    unittest.main()
