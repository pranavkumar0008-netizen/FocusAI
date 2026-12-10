"""Regression tests for Phase 24B security and privacy remediations."""

from datetime import datetime
import os
from pathlib import Path
import unittest
import uuid
from unittest.mock import patch

import database
import database_path
import behavior_intelligence
import input_tracker
import monitor
import main
from browser_context import BrowserContextStore
from voice_evidence import VoiceEvidenceStore


class DebugConfigurationTests(unittest.TestCase):
    def test_debug_is_off_by_default(self):
        self.assertFalse(main.flask_debug_enabled({}))

    def test_debug_requires_explicit_development_opt_in(self):
        self.assertFalse(main.flask_debug_enabled({"FOCUSAI_ENV": "development"}))
        self.assertTrue(main.flask_debug_enabled({
            "FOCUSAI_ENV": "development", "FOCUSAI_DEBUG": "1"
        }))
        self.assertFalse(main.flask_debug_enabled({
            "FOCUSAI_ENV": "staging", "FOCUSAI_DEBUG": "1"
        }))

    def test_release_modes_always_disable_debug(self):
        for environment in ("production", "prod", "release"):
            with self.subTest(environment=environment):
                self.assertFalse(main.flask_debug_enabled({
                    "FOCUSAI_ENV": environment, "FOCUSAI_DEBUG": "true"
                }))


class TrustedSideEffectingGetTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(__file__).resolve().parent / f".phase24-get-{uuid.uuid4().hex}.db"
        self.previous_path = os.environ.get(database_path.DATABASE_PATH_ENV)
        os.environ[database_path.DATABASE_PATH_ENV] = str(self.path)
        database.init_database()
        self.client = main.app.test_client()

    def tearDown(self):
        if self.previous_path is None:
            os.environ.pop(database_path.DATABASE_PATH_ENV, None)
        else:
            os.environ[database_path.DATABASE_PATH_ENV] = self.previous_path
        for path in (self.path, Path(str(self.path) + "-wal"), Path(str(self.path) + "-shm")):
            path.unlink(missing_ok=True)

    def test_session_and_intervention_get_require_trusted_browser_context(self):
        for path in ("/api/user-session", "/api/intervention"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 403)
                allowed = self.client.get(
                    path, headers={"Origin": "http://localhost:5173"}
                )
                self.assertNotEqual(allowed.status_code, 403)

    def test_untrusted_origin_remains_rejected(self):
        response = self.client.get(
            "/api/intervention",
            headers={"Origin": "https://untrusted.example"},
        )
        self.assertEqual(response.status_code, 403)


class ActivityDeletionCacheTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(__file__).resolve().parent / f".phase24-delete-{uuid.uuid4().hex}.db"
        self.previous_path = os.environ.get(database_path.DATABASE_PATH_ENV)
        os.environ[database_path.DATABASE_PATH_ENV] = str(self.path)
        database.init_database()
        self.previous_monitoring = main._monitoring_enabled
        main._monitoring_enabled = False
        main.browser_context_store = BrowserContextStore()
        main.voice_evidence_store = VoiceEvidenceStore(ttl_seconds=600)

    def tearDown(self):
        main._monitoring_enabled = self.previous_monitoring
        if self.previous_path is None:
            os.environ.pop(database_path.DATABASE_PATH_ENV, None)
        else:
            os.environ[database_path.DATABASE_PATH_ENV] = self.previous_path
        for path in (self.path, Path(str(self.path) + "-wal"), Path(str(self.path) + "-shm")):
            path.unlink(missing_ok=True)

    def test_deletion_clears_activity_caches_but_preserves_sessions_and_preferences(self):
        conn = database.get_connection()
        conn.execute(
            "INSERT INTO activity_log (process, window_title, start_time, end_time, duration_seconds) "
            "VALUES (?, ?, ?, ?, ?)",
            ("private-app.exe", "private title", "2026-12-01T10:00:00", "2026-12-01T10:01:00", 60),
        )
        conn.execute(
            "INSERT INTO user_sessions (session_type, duration_seconds, started_at, ends_at, status) "
            "VALUES ('focus', 1500, '2026-12-01T10:00:00', '2026-12-01T10:25:00', 'completed')"
        )
        conn.execute(
            "UPDATE user_sessions SET actual_duration_seconds = 1200, "
            "deep_focus_metrics_available = 1, deep_focus_observed_seconds = 900, "
            "deep_focus_observation_coverage = 0.75, deep_focus_metrics_complete = 0, "
            "deep_focus_focused_seconds = 600, deep_focus_distracted_seconds = 0, "
            "deep_focus_distraction_count = 0 WHERE id = 1"
        )
        conn.commit()
        persisted_session_before = tuple(
            conn.execute("SELECT * FROM user_sessions WHERE id = 1").fetchone()
        )
        conn.close()
        preferences_before = database.get_privacy_preferences()

        with main.current_behavior_lock:
            main.current_behavior_cache.clear()
            main.current_behavior_cache.update({
                **main._empty_behavior_after_activity_deletion(),
                "process": "private-app.exe",
                "title": "private title",
                "status": "active",
                "updated_at": 123,
                "focus_state": "distracted",
                "focus_score": 7,
                "focus_reasons": ["private reason"],
                "ai_reasoning": {"summary": "private reasoning", "reasons": ["private"]},
                "keyboard_count": 9,
                "mouse_count": 3,
                "app_switch_count": 5,
            })
        main.voice_evidence_store.update(
            {"state": "potential_distraction", "confidence": 90},
            now=datetime(2026, 12, 1), monotonic_now=0,
        )
        main.browser_context_store.update("chrome", domain="private.example", monotonic_now=0)
        behavior_intelligence.record_transition("private-app.exe", "distracted")
        behavior_intelligence.record_transition("another-private.exe", "focused")
        input_tracker.keyboard_count = 9
        input_tracker.mouse_count = 3
        monitor.app_switch_count = 5

        response = main.app.test_client().post(
            "/api/privacy/activity/delete",
            headers={"Origin": "http://localhost:5173"},
            json={"confirm": True},
        )
        self.assertEqual(response.status_code, 200)
        activity_response = main.app.test_client().get(
            "/api/activity", headers={"Origin": "http://localhost:5173"}
        )
        payload = activity_response.get_json()
        self.assertEqual(payload["status"], "paused")
        self.assertEqual(payload["process"], "Unknown")
        self.assertEqual(payload["focus_score"], None)
        self.assertEqual(payload["focus_reasons"], [])
        self.assertEqual(payload["keyboard_count"], 0)
        self.assertEqual(payload["mouse_count"], 0)
        self.assertEqual(payload["app_switch_count"], 0)
        self.assertEqual(payload["browser_context"], {"available": False})
        self.assertEqual(payload["voice_context"], {"available": False})
        self.assertNotIn("private-app.exe", str(payload))
        self.assertNotIn("private title", str(payload))
        self.assertNotIn("private reasoning", str(payload))
        self.assertEqual(database.get_privacy_preferences(), preferences_before)
        conn = database.get_connection()
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM activity_log").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM user_sessions").fetchone()[0], 1)
            self.assertEqual(
                tuple(conn.execute("SELECT * FROM user_sessions WHERE id = 1").fetchone()),
                persisted_session_before,
            )
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
