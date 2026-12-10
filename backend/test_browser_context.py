import json
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from browser_context import (
    BROWSER_CONTEXT_TTL_SECONDS,
    BrowserContextAuthorizationError,
    BrowserContextStore,
    BrowserContextValidationError,
    classify_domain,
    normalize_browser_domain,
    normalize_browser_url,
    public_browser_context,
)
from reasoning_engine import generate_ai_reasoning


class BrowserContextNormalizationTests(unittest.TestCase):
    def test_normalizes_github_url_and_discards_path_query_fragment(self):
        url = "https://www.github.com/user/repo?private=1#section"
        self.assertEqual(normalize_browser_url(url), "github.com")

    def test_domain_only_payload_is_normalized(self):
        self.assertEqual(normalize_browser_domain("www.github.com"), "github.com")
        self.assertEqual(normalize_browser_url("http://[::1]:5000/status"), "::1")

    def test_rejects_malformed_urls(self):
        for url in ("", "https://", "not a url", "file:///C:/private.txt", "chrome://settings"):
            with self.subTest(url=url), self.assertRaises(BrowserContextValidationError):
                normalize_browser_url(url)

    def test_rejects_oversized_urls_without_echoing_input(self):
        with self.assertRaises(BrowserContextValidationError) as caught:
            normalize_browser_url("https://example.com/" + "x" * 3000)
        self.assertNotIn("example.com", str(caught.exception))

    def test_rejects_credentials_and_invalid_domain_syntax(self):
        with self.assertRaises(BrowserContextValidationError):
            normalize_browser_url("https://user:password@example.com/")
        with self.assertRaises(BrowserContextValidationError):
            normalize_browser_domain("example.com/path")

    def test_classifies_domains_cautiously(self):
        self.assertEqual(classify_domain("github.com")["category"], "coding")
        self.assertEqual(classify_domain("github.com")["context_state"], "productive")
        self.assertEqual(classify_domain("instagram.com")["category"], "social_media")
        self.assertEqual(
            classify_domain("instagram.com")["context_state"],
            "potential_distraction",
        )
        self.assertEqual(classify_domain("youtube.com")["category"], "entertainment")
        self.assertEqual(classify_domain("youtube.com")["context_state"], "neutral")
        self.assertNotEqual(classify_domain("youtube.com")["context_state"], "potential_distraction")
        self.assertEqual(classify_domain("google.com")["category"], "research")
        self.assertEqual(classify_domain("google.com")["context_state"], "unknown")


class BrowserContextStoreTests(unittest.TestCase):
    def test_context_expires_and_new_observation_refreshes_it(self):
        store = BrowserContextStore(ttl_seconds=10)
        timestamp = datetime(2026, 1, 1, 12, 0, 0)
        result = store.update(
            "chrome", url="https://github.com/path?secret=value#fragment",
            now=timestamp, monotonic_now=100,
        )
        self.assertEqual(result["domain"], "github.com")
        self.assertEqual(store.get(monotonic_now=109)["domain"], "github.com")
        self.assertEqual(store.get(monotonic_now=110), {"available": False})

        store.update(
            "chrome", domain="instagram.com",
            now=timestamp + timedelta(seconds=20), monotonic_now=200,
        )
        self.assertEqual(store.get(monotonic_now=201)["domain"], "instagram.com")

    def test_disabled_provider_clears_context(self):
        store = BrowserContextStore()
        store.update("chrome", domain="github.com", monotonic_now=1)
        store.clear()
        self.assertEqual(store.get(monotonic_now=2), {"available": False})

    def test_clear_revision_rejects_delayed_update_and_fresh_update_recovers(self):
        store = BrowserContextStore()
        old_revision = store.begin_action("update", monotonic_now=10)
        store.begin_action("clear", monotonic_now=11)
        delayed = store.update(
            "chrome", domain="github.com", revision=old_revision, monotonic_now=12
        )
        self.assertIsNone(delayed)
        self.assertEqual(store.get(monotonic_now=12), {"available": False})

        fresh_revision = store.begin_action("update", monotonic_now=13)
        fresh = store.update(
            "chrome", domain="instagram.com", revision=fresh_revision, monotonic_now=14
        )
        self.assertEqual(fresh["domain"], "instagram.com")

    def test_expired_update_revision_is_rejected(self):
        store = BrowserContextStore()
        revision = store.begin_action("update", monotonic_now=10)
        self.assertIsNone(store.update(
            "chrome", domain="github.com", revision=revision, monotonic_now=21
        ))
        self.assertEqual(store.get(monotonic_now=21), {"available": False})

    def test_rejects_unsupported_browser(self):
        with self.assertRaises(BrowserContextValidationError):
            BrowserContextStore().update("firefox", domain="github.com")

    def test_state_contains_no_full_url_path_query_or_fragment(self):
        store = BrowserContextStore()
        context = store.update(
            "chrome",
            url="https://www.github.com/private/repo?token=secret#section",
            monotonic_now=1,
        )
        encoded = json.dumps(context)
        self.assertIn("github.com", encoded)
        for sensitive_part in ("https://", "/private", "token=secret", "#section"):
            self.assertNotIn(sensitive_part, encoded)

    def test_public_context_omits_domain(self):
        context = BrowserContextStore().update(
            "chrome", domain="github.com", monotonic_now=1
        )
        public = public_browser_context(context)
        self.assertNotIn("domain", public)
        self.assertNotIn("url", public)

    def test_pairing_is_loopback_bound_and_single_extension(self):
        store = BrowserContextStore()
        origin = "chrome-extension://" + "a" * 32
        token = store.pair(origin, "127.0.0.1")
        self.assertTrue(store.authorize(origin, token, "127.0.0.1"))
        self.assertFalse(store.authorize(origin, token, "192.168.1.2"))
        with self.assertRaises(BrowserContextAuthorizationError):
            store.pair("chrome-extension://" + "b" * 32, "127.0.0.1")


def _focused_behavior(context=None):
    return {
        "status": "active",
        "process": "chrome.exe",
        "title": "private title is not browser context",
        "focus_state": "focused",
        "focus_score": 80,
        "session_duration": 120,
        "app_switch_count": 0,
        "focus_reasons": [],
        "distraction_intelligence": {"level": "low", "score": 10, "reasons": []},
        "behavior_intelligence": {"pattern": "normal", "confidence": 0, "reasons": []},
        "features": {},
        **({"browser_context": context} if context is not None else {}),
    }


class BrowserContextReasoningTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 1, 1, 12, 0, 0)

    def test_missing_context_preserves_existing_reasoning(self):
        behavior = _focused_behavior()
        baseline = {"focus_session_count": 0, "distraction_session_count": 0}
        before = generate_ai_reasoning(behavior, baseline=baseline, now=self.now)
        behavior["browser_context"] = {"available": False}
        after = generate_ai_reasoning(behavior, baseline=baseline, now=self.now)
        self.assertEqual(before, after)

    def test_stale_context_is_ignored(self):
        behavior = _focused_behavior({
            "available": True,
            "category": "social_media",
            "context_state": "potential_distraction",
            "confidence": 58,
            "observed_at": (self.now - timedelta(seconds=BROWSER_CONTEXT_TTL_SECONDS + 1)).isoformat(),
        })
        result = generate_ai_reasoning(behavior, now=self.now)
        self.assertFalse(result["signals"]["browser_context"]["available"])
        self.assertEqual(result["state"], "focused")

    def test_fresh_productive_context_supports_focused_activity_without_overwriting_state(self):
        behavior = _focused_behavior({
            "available": True,
            "category": "coding",
            "context_state": "productive",
            "confidence": 70,
            "observed_at": self.now.isoformat(),
        })
        result = generate_ai_reasoning(behavior, now=self.now)
        self.assertEqual(result["state"], "focused")
        self.assertEqual(result["signals"]["activity"]["focus_state"], "focused")
        self.assertTrue(result["signals"]["browser_context"]["available"])
        self.assertTrue(any("browser context" in reason for reason in result["reasons"]))

    def test_distraction_context_supports_but_does_not_create_distraction_reasoning(self):
        context = {
            "available": True,
            "category": "social_media",
            "context_state": "potential_distraction",
            "confidence": 58,
            "observed_at": self.now.isoformat(),
        }
        focused_result = generate_ai_reasoning(
            _focused_behavior(context), now=self.now
        )
        self.assertEqual(focused_result["state"], "focused")

        distracted = _focused_behavior(context)
        distracted.update({
            "focus_state": "distracted",
            "distraction_intelligence": {"level": "high", "score": 80, "reasons": ["Existing distraction signals are high."]},
        })
        result = generate_ai_reasoning(distracted, now=self.now)
        self.assertEqual(result["state"], "possible_distraction")
        self.assertTrue(any("browser context" in reason for reason in result["reasons"]))

    def test_research_and_entertainment_remain_ambiguous(self):
        for category, state in (("research", "unknown"), ("entertainment", "neutral")):
            behavior = _focused_behavior({
                "available": True,
                "category": category,
                "context_state": state,
                "confidence": 30,
                "observed_at": self.now.isoformat(),
            })
            result = generate_ai_reasoning(behavior, now=self.now)
            self.assertEqual(result["state"], "focused")

    def test_browser_context_alone_does_not_create_intervention(self):
        from intervention_engine import InterventionController

        context = {
            "available": True,
            "category": "social_media",
            "context_state": "potential_distraction",
            "confidence": 58,
            "observed_at": self.now.isoformat(),
        }
        behavior = _focused_behavior(context)
        behavior["focus_state"] = "neutral"
        behavior["ai_reasoning"] = generate_ai_reasoning(behavior, now=self.now)
        response = InterventionController().recommend(
            behavior,
            {"available": True, "state": "low"},
            now=self.now,
        )
        self.assertFalse(response["should_intervene"])
        self.assertEqual(response["type"], "none")


class BrowserContextIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Import the Flask app without starting its background collectors or
        # running database initialization as a side effect of the test.
        import database
        import input_tracker
        import monitor

        with (
            patch.object(database, "init_database"),
            patch.object(input_tracker, "start_input_tracking"),
            patch.object(monitor, "start_app_monitoring"),
            patch.object(threading.Thread, "start"),
        ):
            import main
        cls.main = main
        cls.client = main.app.test_client()

    def setUp(self):
        self.main.browser_context_store = BrowserContextStore()
        self.origin = "chrome-extension://" + "a" * 32
        self.token = self.client.post(
            "/api/browser-context/pair",
            headers={"Origin": self.origin},
            json={},
        ).get_json()["pairing_token"]
        self.headers = {
            "Origin": self.origin,
            "Authorization": f"Bearer {self.token}",
        }

    def update_revision(self):
        response = self.client.post(
            "/api/browser-context/revision",
            headers=self.headers,
            json={"action": "update"},
        )
        self.assertEqual(response.status_code, 200)
        return response.get_json()["revision"]

    def post_context(self, url, revision=None):
        return self.client.post(
            "/api/browser-context",
            headers=self.headers,
            json={
                "browser": "chrome",
                "url": url,
                "revision": self.update_revision() if revision is None else revision,
            },
        )

    def test_endpoint_accepts_context_without_echo_or_persistence(self):
        with patch.object(self.main, "log_activity") as activity_writer:
            response = self.post_context(
                "https://www.github.com/a/b?secret=1#part"
            )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("github.com", response.get_data(as_text=True))
        self.assertNotIn("secret", response.get_data(as_text=True))
        self.assertEqual(self.main.browser_context_store.get()["domain"], "github.com")
        activity_writer.assert_not_called()

    def test_rejects_missing_auth_and_non_loopback_requests(self):
        response = self.client.post(
            "/api/browser-context",
            headers={"Origin": self.origin},
            json={"browser": "chrome", "url": "https://github.com"},
        )
        self.assertEqual(response.status_code, 401)

        response = self.client.post(
            "/api/browser-context/pair",
            headers={"Origin": self.origin},
            json={},
            environ_overrides={"REMOTE_ADDR": "192.168.1.4"},
        )
        self.assertEqual(response.status_code, 403)

    def test_disabled_extension_clears_backend_context(self):
        self.post_context("https://github.com")
        response = self.client.post(
            "/api/browser-context",
            headers=self.headers,
            json={"enabled": False},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.main.browser_context_store.get(), {"available": False})

    def test_late_update_after_pause_clear_is_rejected(self):
        delayed_revision = self.update_revision()
        clear_response = self.client.post(
            "/api/browser-context/revision",
            headers=self.headers,
            json={"action": "clear"},
        )
        self.assertEqual(clear_response.status_code, 200)
        self.assertFalse(clear_response.get_json()["available"])

        delayed_response = self.post_context("https://github.com", delayed_revision)
        self.assertEqual(delayed_response.status_code, 409)
        self.assertFalse(self.client.get("/api/browser-context").get_json()["context_available"])

    def test_revision_endpoint_requires_pairing_and_valid_action(self):
        unauthorized = self.client.post("/api/browser-context/revision", json={"action": "clear"})
        self.assertEqual(unauthorized.status_code, 401)
        invalid = self.client.post(
            "/api/browser-context/revision", headers=self.headers, json={"action": "delete"}
        )
        self.assertEqual(invalid.status_code, 400)

    def test_malformed_json_is_rejected_without_echo(self):
        response = self.client.post(
            "/api/browser-context",
            headers={**self.headers, "Content-Type": "application/json"},
            data="{not json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("not json", response.get_data(as_text=True))

    def test_rejects_unsupported_and_malformed_payloads_without_echo(self):
        for payload in (
            {"browser": "firefox", "url": "https://github.com"},
            {"browser": "chrome", "url": "file:///private/path"},
            {"browser": "chrome", "url": "https://github.com/" + "x" * 2100},
            {"browser": "chrome", "url": "https://github.com", "transcript": "private"},
        ):
            payload["revision"] = self.update_revision()
            response = self.client.post(
                "/api/browser-context", headers=self.headers, json=payload
            )
            self.assertEqual(response.status_code, 400)
            self.assertNotIn("github.com", response.get_data(as_text=True))
            self.assertNotIn("private", response.get_data(as_text=True))

    def test_status_and_activity_api_do_not_return_domain_or_token(self):
        self.main.browser_context_store.update(
            "chrome", domain="github.com"
        )
        status = self.client.get("/api/browser-context").get_json()
        self.assertTrue(status["context_available"])
        self.assertNotIn("domain", status)
        self.assertNotIn(self.token, json.dumps(status))

        behavior = _focused_behavior(public_browser_context(
            self.main.browser_context_store.get()
        ))
        behavior["updated_at"] = 123
        with self.main.current_behavior_lock:
            self.main.current_behavior_cache.clear()
            self.main.current_behavior_cache.update(behavior)
        with (
            patch.object(self.main, "get_today_stats", return_value={}),
            patch.object(self.main, "get_session_stats", return_value={}),
        ):
            activity = self.client.get("/api/activity").get_json()
        serialized = json.dumps(activity)
        self.assertNotIn("github.com", serialized)
        self.assertNotIn("domain", activity["browser_context"])
        self.assertNotIn(self.token, serialized)

    def test_context_is_only_live_while_chrome_is_foreground(self):
        self.main.browser_context_store.update(
            "chrome", domain="github.com"
        )
        self.assertTrue(
            self.main.get_live_browser_context("chrome.exe")["available"]
        )
        self.assertEqual(
            self.main.get_live_browser_context("Code.exe"),
            {"available": False},
        )

    def test_single_tab_context_update_does_not_increment_app_switch_count(self):
        import monitor

        before = monitor.get_app_switch_count()
        self.main.browser_context_store.update(
            "chrome", domain="instagram.com"
        )
        self.assertEqual(monitor.get_app_switch_count(), before)


class BrowserExtensionPrivacyTests(unittest.TestCase):
    def test_extension_permissions_and_code_avoid_page_data_apis(self):
        root = Path(__file__).resolve().parent.parent / "browser_extension"
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        worker = (root / "service_worker.js").read_text(encoding="utf-8")
        self.assertEqual(manifest["manifest_version"], 3)
        self.assertEqual(set(manifest["permissions"]), {"tabs", "storage", "alarms"})
        for forbidden in ("webRequest", "scripting", "history", "captureVisibleTab", "content_scripts"):
            self.assertNotIn(forbidden, worker)
            self.assertNotIn(forbidden, json.dumps(manifest))
        self.assertIn('active: true', worker)
        self.assertIn('parsed.hostname', worker)

    def test_extension_ui_has_explicit_consent_and_privacy_text(self):
        root = Path(__file__).resolve().parent.parent / "browser_extension"
        popup = (root / "popup.html").read_text(encoding="utf-8")
        popup_script = (root / "popup.js").read_text(encoding="utf-8")
        self.assertIn("Enable", popup)
        self.assertIn('"Pause"', popup_script)
        self.assertIn("Only the active tab's domain", popup)
        self.assertIn("Page contents and full URLs are not stored", popup)
        self.assertIn("Chrome only", popup)


if __name__ == "__main__":
    unittest.main()
