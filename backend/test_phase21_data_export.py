import json
import os
from datetime import datetime, timedelta
from pathlib import Path
import sqlite3
import unittest
import uuid
from unittest.mock import patch

import database
import database_path
import main


class PrivacyDataExportTests(unittest.TestCase):
    def setUp(self):
        self.database_file = (
            Path(__file__).resolve().parent / f".phase21-{uuid.uuid4().hex}.db"
        )
        self.previous_path = os.environ.get(database_path.DATABASE_PATH_ENV)
        os.environ[database_path.DATABASE_PATH_ENV] = str(self.database_file)
        database.init_database()
        self.client = main.app.test_client()

    def tearDown(self):
        if self.previous_path is None:
            os.environ.pop(database_path.DATABASE_PATH_ENV, None)
        else:
            os.environ[database_path.DATABASE_PATH_ENV] = self.previous_path
        for path in (
            self.database_file,
            Path(str(self.database_file) + "-wal"),
            Path(str(self.database_file) + "-shm"),
        ):
            if path.exists():
                path.unlink()

    def _insert_activity(self, process, title, start, end, duration):
        connection = database.get_connection()
        try:
            connection.execute(
                "INSERT INTO activity_log "
                "(process, window_title, start_time, end_time, duration_seconds) "
                "VALUES (?, ?, ?, ?, ?)",
                (process, title, start, end, duration),
            )
            connection.commit()
        finally:
            connection.close()

    def _insert_session(
        self, session_type, status, measurements=None, **measurement_overrides
    ):
        now = datetime(2026, 10, 24, 10, 0, 0)
        fields = {
            "session_type": session_type,
            "duration_seconds": 1500 if session_type == "focus" else 300,
            "planned_duration_seconds": 1500 if session_type == "focus" else 300,
            "actual_duration_seconds": None,
            "started_at": now.isoformat(),
            "ends_at": (now + timedelta(seconds=1500)).isoformat(),
            "finished_at": None,
            "status": status,
            "deep_focus_metrics_available": None,
            "deep_focus_observed_seconds": None,
            "deep_focus_observation_coverage": None,
            "deep_focus_metrics_complete": None,
            "deep_focus_focused_seconds": None,
            "deep_focus_distracted_seconds": None,
            "deep_focus_distraction_count": None,
            "deep_focus_interruptions": None,
            "deep_focus_switch_count": None,
            "deep_focus_switch_count_complete": None,
        }
        fields.update(measurements or {})
        fields.update(measurement_overrides)
        columns = ", ".join(f'"{column}"' for column in fields)
        placeholders = ", ".join("?" for _ in fields)
        connection = database.get_connection()
        try:
            cursor = connection.execute(
                f"INSERT INTO user_sessions ({columns}) VALUES ({placeholders})",
                list(fields.values()),
            )
            connection.commit()
            return cursor.lastrowid
        finally:
            connection.close()

    def _export(self):
        response = self.client.get(
            "/api/privacy/export",
            base_url="http://127.0.0.1:5000",
        )
        return response, response.get_json()

    def test_empty_database_returns_explicit_empty_download(self):
        response, payload = self._export()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(payload["empty"])
        self.assertEqual(payload["format_version"], 1)
        self.assertEqual(payload["data"], {
            "activity_records": [],
            "mobile_usage": [],
            "user_sessions": [],
        })
        self.assertEqual(response.mimetype, "application/json")
        self.assertRegex(
            response.headers["Content-Disposition"],
            r'^attachment; filename="focusai-data-export-\d{8}T\d{6}\.json"$',
        )
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_export_contains_only_approved_activity_and_session_fields(self):
        self._insert_activity(
            "Code.exe", "Private window title", "2026-10-24T09:00:00",
            "2026-10-24T09:01:00", 60,
        )
        unavailable_id = self._insert_session("focus", "ended_early", {
            "deep_focus_metrics_available": 0,
        })
        measured_zero_id = self._insert_session("focus", "completed", {
            "actual_duration_seconds": 1500,
            "deep_focus_metrics_available": 1,
            "deep_focus_observed_seconds": 1500,
            "deep_focus_observation_coverage": 1.0,
            "deep_focus_metrics_complete": 1,
            "deep_focus_focused_seconds": 1500,
            "deep_focus_distracted_seconds": 0,
            "deep_focus_distraction_count": 0,
            "deep_focus_interruptions": 0,
            "deep_focus_switch_count": 0,
            "deep_focus_switch_count_complete": 1,
        })
        partial_id = self._insert_session("focus", "ended_early", {
            "deep_focus_metrics_available": 1,
            "deep_focus_observed_seconds": 300,
            "deep_focus_observation_coverage": 0.2,
            "deep_focus_metrics_complete": 0,
            "deep_focus_focused_seconds": 300,
            "deep_focus_distracted_seconds": 0,
            "deep_focus_distraction_count": 0,
            "deep_focus_interruptions": 0,
            "deep_focus_switch_count": 2,
            "deep_focus_switch_count_complete": 0,
        })
        break_id = self._insert_session("break", "completed", {
            "actual_duration_seconds": 300,
        })

        response, payload = self._export()
        serialized = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(payload["empty"])
        self.assertEqual(len(payload["data"]["activity_records"]), 1)
        activity = payload["data"]["activity_records"][0]
        self.assertEqual(set(activity), {
            "id", "process", "start_time", "end_time", "duration_seconds",
        })
        self.assertNotIn("window_title", serialized)
        self.assertNotIn("Private window title", serialized)
        self.assertNotIn("browser_context", serialized)
        self.assertNotIn("voice_context", serialized)
        self.assertNotIn("pairing_token", serialized)

        sessions = {item["id"]: item for item in payload["data"]["user_sessions"]}
        self.assertEqual(set(sessions), {unavailable_id, measured_zero_id, partial_id, break_id})
        unavailable = sessions[unavailable_id]
        self.assertEqual(unavailable["deep_focus_metrics_available"], 0)
        self.assertIsNone(unavailable["deep_focus_observation_coverage"])
        measured_zero = sessions[measured_zero_id]
        self.assertEqual(measured_zero["deep_focus_distraction_count"], 0)
        self.assertEqual(measured_zero["deep_focus_observation_coverage"], 1.0)
        partial = sessions[partial_id]
        self.assertEqual(partial["deep_focus_observation_coverage"], 0.2)
        self.assertEqual(partial["deep_focus_switch_count"], 2)
        self.assertEqual(partial["deep_focus_switch_count_complete"], 0)
        self.assertEqual(sessions[break_id]["session_type"], "break")

    def test_export_is_read_only_and_does_not_finalize_expired_active_session(self):
        self._insert_activity(
            "Editor.exe", "private", "2026-10-24T09:00:00", None, 0,
        )
        session_id = self._insert_session(
            "focus", "active", started_at="2020-01-01T00:00:00",
            ends_at="2020-01-01T00:25:00",
        )
        connection = database.get_connection()
        try:
            before_activity = [tuple(row) for row in connection.execute(
                "SELECT id, process, window_title, start_time, end_time, duration_seconds "
                "FROM activity_log ORDER BY id"
            )]
            before_session = tuple(connection.execute(
                "SELECT * FROM user_sessions WHERE id = ?", (session_id,)
            ).fetchone())
            before_schema = [tuple(row) for row in connection.execute(
                "PRAGMA table_info(user_sessions)"
            )]
        finally:
            connection.close()

        response, _ = self._export()
        self.assertEqual(response.status_code, 200)

        connection = database.get_connection()
        try:
            after_activity = [tuple(row) for row in connection.execute(
                "SELECT id, process, window_title, start_time, end_time, duration_seconds "
                "FROM activity_log ORDER BY id"
            )]
            after_session = tuple(connection.execute(
                "SELECT * FROM user_sessions WHERE id = ?", (session_id,)
            ).fetchone())
            after_schema = [tuple(row) for row in connection.execute(
                "PRAGMA table_info(user_sessions)"
            )]
        finally:
            connection.close()
        self.assertEqual(after_activity, before_activity)
        self.assertEqual(after_session, before_session)
        self.assertEqual(after_schema, before_schema)
        self.assertEqual(after_session[6], "active")

    def test_export_reflects_retention_and_deletion_without_restoring_removed_rows(self):
        current = datetime(2026, 10, 24, 10, 0, 0)
        old = (current - timedelta(days=60)).isoformat(timespec="seconds")
        recent = (current - timedelta(days=1)).isoformat(timespec="seconds")
        self._insert_activity("Old.exe", "old title", old, old, 20)
        self._insert_activity("Recent.exe", "recent title", recent, recent, 20)
        session_id = self._insert_session("break", "completed")

        self.assertEqual(database.cleanup_expired_activity(30, now=current), 1)
        _, after_retention = self._export()
        self.assertEqual(
            [row["process"] for row in after_retention["data"]["activity_records"]],
            ["Recent.exe"],
        )
        self.assertEqual(len(after_retention["data"]["user_sessions"]), 1)

        self.assertEqual(database.delete_activity_history(), 1)
        _, after_delete = self._export()
        self.assertEqual(after_delete["data"]["activity_records"], [])
        self.assertEqual(after_delete["data"]["user_sessions"][0]["id"], session_id)
        self.assertFalse(after_delete["empty"])

    def test_local_request_protection_rejects_untrusted_origin_and_remote_client(self):
        rejected_origin = self.client.get(
            "/api/privacy/export",
            base_url="http://127.0.0.1:5000",
            headers={"Origin": "https://untrusted.example"},
        )
        remote_client = self.client.get(
            "/api/privacy/export",
            base_url="http://127.0.0.1:5000",
            environ_base={"REMOTE_ADDR": "8.8.8.8"},
        )
        self.assertEqual(rejected_origin.status_code, 403)
        self.assertEqual(remote_client.status_code, 403)

    def test_export_read_failure_returns_generic_error_without_sensitive_details(self):
        with patch.object(
            main,
            "get_privacy_export_records",
            side_effect=sqlite3.OperationalError("C:\\private\\focusai.db locked"),
        ):
            response = self.client.get(
                "/api/privacy/export",
                base_url="http://127.0.0.1:5000",
            )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json(), {
            "error": "FocusAI data export is temporarily unavailable."
        })
        self.assertNotIn("focusai.db", response.get_data(as_text=True))

    def test_read_only_export_path_does_not_create_missing_database(self):
        self.database_file.unlink()
        result = database.get_privacy_export_records()
        self.assertEqual(result, {"activity_records": [], "user_sessions": [], "mobile_usage": []})
        self.assertFalse(self.database_file.exists())


if __name__ == "__main__":
    unittest.main()
