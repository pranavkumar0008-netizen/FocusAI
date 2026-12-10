import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

from desktop_notifications import (
    NOTIFICATION_MESSAGE,
    NOTIFICATION_TITLE,
    RecommendationNotificationDeduplicator,
    notify_recommendation_once,
)
from intervention_engine import (
    InterventionController,
    SUSTAINED_AUTOMATIC_FOCUS_SECONDS,
    SUSTAINED_MANUAL_FOCUS_SECONDS,
)
from reasoning_engine import generate_ai_reasoning
from voice_evidence import VoiceEvidenceStore


def _focused_behavior(voice=None):
    return {
        "status": "active",
        "process": "code.exe",
        "title": "PRIVATE WINDOW TITLE",
        "focus_state": "focused",
        "focus_score": 90,
        "session_duration": 600,
        "app_switch_count": 0,
        "ai_reasoning": {"state": "focused", "confidence": 75, "reasons": []},
        "distraction_intelligence": {"level": "low", "score": 10},
        "behavior_intelligence": {"pattern": "normal", "confidence": 0},
        "voice_context": voice or {"available": False},
    }


def _strong_distraction(voice=None):
    behavior = _focused_behavior(voice)
    behavior.update({
        "process": "chrome.exe",
        "focus_state": "distracted",
        "focus_score": 20,
        "ai_reasoning": {
            "state": "possible_distraction",
            "confidence": 82,
            "reasons": [],
        },
        "distraction_intelligence": {"level": "high", "score": 85},
        "behavior_intelligence": {
            "pattern": "meaningful_distraction",
            "meaningful_distraction": {"detected": True, "count": 2},
            "recent_switches": 5,
        },
    })
    return behavior


class VoiceEvidenceStoreTests(unittest.TestCase):
    def test_store_keeps_only_short_lived_structured_signal(self):
        store = VoiceEvidenceStore(ttl_seconds=120)
        self.assertTrue(store.update({
            "state": "potential_distraction",
            "confidence": 73,
            "transcript": "private conversation text",
        }, now=datetime(2026, 1, 1), monotonic_now=10))
        result = store.get(monotonic_now=129)
        self.assertEqual(result["state"], "potential_distraction")
        self.assertNotIn("transcript", result)
        self.assertEqual(set(result), {"state", "confidence", "timestamp", "available"})

    def test_expired_signal_is_unavailable(self):
        store = VoiceEvidenceStore(ttl_seconds=120)
        store.update({"state": "personal_social", "confidence": 65}, monotonic_now=10)
        self.assertEqual(store.get(monotonic_now=130), {"available": False})

    def test_new_store_has_no_signal_after_backend_restart(self):
        first_run = VoiceEvidenceStore()
        first_run.update({"state": "work_study", "confidence": 75})
        restarted_process = VoiceEvidenceStore()
        self.assertEqual(restarted_process.get(), {"available": False})

    def test_expired_voice_context_cannot_add_intervention_evidence(self):
        store = VoiceEvidenceStore(ttl_seconds=120)
        store.update({
            "state": "potential_distraction",
            "confidence": 80,
        }, monotonic_now=10)
        expired_context = store.get(monotonic_now=130)
        behavior = _focused_behavior(expired_context)
        behavior["focus_state"] = "neutral"
        behavior["ai_reasoning"] = {"state": "uncertain"}
        result = InterventionController().recommend(behavior, {})
        self.assertFalse(result["should_intervene"])


class UnifiedReasoningTests(unittest.TestCase):
    def test_voice_is_context_and_does_not_change_computer_state_or_confidence(self):
        behavior = _focused_behavior()
        without_voice = generate_ai_reasoning(behavior)
        with_voice = generate_ai_reasoning(
            behavior,
            voice_evidence={
                "available": True,
                "state": "work_study",
                "confidence": 80,
                "timestamp": "2026-01-01T10:00:00",
            },
        )
        self.assertEqual(with_voice["state"], without_voice["state"])
        self.assertEqual(with_voice["confidence"], without_voice["confidence"])
        self.assertEqual(with_voice["signals"]["voice_context"]["state"], "work_study")

    def test_potential_voice_adds_support_without_raw_text(self):
        behavior = _strong_distraction()
        result = generate_ai_reasoning(
            behavior,
            voice_evidence={
                "available": True,
                "state": "potential_distraction",
                "confidence": 70,
                "timestamp": "2026-01-01T10:00:00",
            },
        )
        self.assertEqual(result["state"], "possible_distraction")
        self.assertTrue(any("voice context" in reason.lower() for reason in result["reasons"]))
        self.assertNotIn("PRIVATE WINDOW TITLE", str(result["signals"]["voice_context"]))


class ExistingInterventionTests(unittest.TestCase):
    def test_existing_focus_thresholds_and_intervention_gates_are_unchanged(self):
        self.assertEqual(SUSTAINED_AUTOMATIC_FOCUS_SECONDS, 60 * 60)
        self.assertEqual(SUSTAINED_MANUAL_FOCUS_SECONDS, 25 * 60)
        below_threshold = _focused_behavior()
        below_threshold["session_duration"] = SUSTAINED_AUTOMATIC_FOCUS_SECONDS - 1
        self.assertFalse(
            InterventionController().recommend(below_threshold, {})["should_intervene"]
        )

        at_threshold = _focused_behavior()
        at_threshold["session_duration"] = SUSTAINED_AUTOMATIC_FOCUS_SECONDS
        break_result = InterventionController().recommend(at_threshold, {})
        self.assertTrue(break_result["should_intervene"])
        self.assertEqual(break_result["type"], "break")

        one_episode = _strong_distraction()
        one_episode["behavior_intelligence"]["meaningful_distraction"]["count"] = 1
        self.assertFalse(
            InterventionController().recommend(one_episode, {})["should_intervene"]
        )

    def test_deep_focus_reason_uses_relevant_historical_and_current_evidence(self):
        controller = InterventionController()
        behavior = _focused_behavior()
        behavior.update({
            "ai_reasoning": {"state": "possible_focus_loss"},
            "behavior_intelligence": {
                "pattern": "repeated_switching",
                "repeated_switching": {"detected": True},
                "recent_switches": 8,
            },
        })
        prediction = {
            "available": True,
            "state": "elevated",
            "confidence_level": "medium",
            "signals": {
                "overall_baseline": {
                    "distraction_episodes_per_observed_hour": 1.0,
                },
                "time_of_day": {
                    "available": True,
                    "pattern_suggests_elevated_risk": True,
                    "bucket": "afternoon",
                    "distraction_episodes_per_observed_hour": 2.5,
                    "observed_days": 4,
                },
            },
        }

        result = controller.recommend(behavior, prediction)
        self.assertTrue(result["should_intervene"])
        self.assertIn("afternoon", result["reason"])
        self.assertIn("2.5 per observed hour", result["reason"])
        self.assertIn("4 observed days", result["reason"])
        self.assertIn("not a cause", result["reason"])
        self.assertIn("repeated application switching", result["reason"])
        self.assertNotIn("PRIVATE WINDOW TITLE", result["reason"])

    def test_deep_focus_reason_falls_back_when_prediction_detail_is_missing(self):
        controller = InterventionController()
        behavior = _focused_behavior()
        behavior.update({
            "ai_reasoning": {"state": "possible_focus_loss"},
            "behavior_intelligence": {
                "pattern": "repeated_switching",
                "repeated_switching": {"detected": True},
            },
        })

        result = controller.recommend(behavior, {"state": "elevated"})
        self.assertTrue(result["should_intervene"])
        self.assertEqual(
            result["reason"],
            "Elevated historical risk is supported by current FocusAI switching or interruption signals.",
        )

    def test_deep_focus_explanation_ignores_malformed_or_private_prediction_text(self):
        controller = InterventionController()
        behavior = _focused_behavior()
        behavior.update({
            "ai_reasoning": {"state": "possible_focus_loss"},
            "behavior_intelligence": {
                "pattern": "repeated_switching",
                "repeated_switching": {"detected": True},
            },
        })
        result = controller.recommend(behavior, {
            "state": "elevated",
            "reasons": ["PRIVATE WINDOW TITLE https://secret.invalid/?token=abc"],
            "signals": {"time_of_day": {
                "available": True,
                "pattern_suggests_elevated_risk": True,
                "bucket": "private-domain",
                "distraction_episodes_per_observed_hour": float("nan"),
            }},
        })
        self.assertNotIn("PRIVATE WINDOW TITLE", result["reason"])
        self.assertNotIn("secret.invalid", result["reason"])
        self.assertIn("Elevated historical risk", result["reason"])

    def test_reset_reason_uses_episode_count_without_private_activity_text(self):
        controller = InterventionController()
        behavior = _strong_distraction()
        behavior["title"] = "PRIVATE WINDOW TITLE"
        behavior["behavior_intelligence"]["meaningful_distraction"]["count"] = 4

        result = controller.recommend(behavior, {})
        self.assertTrue(result["should_intervene"])
        self.assertIn("4 meaningful recent distraction episodes", result["reason"])
        self.assertNotIn("PRIVATE WINDOW TITLE", result["reason"])

    def test_stale_behavior_does_not_get_a_specific_current_evidence_explanation(self):
        controller = InterventionController()
        behavior = _strong_distraction()
        behavior["status"] = "stale"
        result = controller.recommend(behavior, {"state": "elevated"})
        self.assertFalse(result["should_intervene"])

    def test_work_study_voice_and_focused_computer_do_not_trigger(self):
        controller = InterventionController()
        behavior = _focused_behavior({"available": True, "state": "work_study", "confidence": 80})
        result = controller.recommend(behavior, {"available": True, "state": "low"})
        self.assertFalse(result["should_intervene"])

    def test_personal_voice_and_focused_code_do_not_trigger(self):
        controller = InterventionController()
        behavior = _focused_behavior({"available": True, "state": "personal_social", "confidence": 70})
        result = controller.recommend(behavior, {"available": True, "state": "low"})
        self.assertFalse(result["should_intervene"])

    def test_potential_voice_supports_existing_strong_reset_evidence(self):
        controller = InterventionController()
        behavior = _strong_distraction({
            "available": True,
            "state": "potential_distraction",
            "confidence": 75,
            "timestamp": "2026-01-01T10:00:00",
        })
        result = controller.recommend(behavior, {})
        self.assertTrue(result["should_intervene"])
        self.assertEqual(result["type"], "reset")
        self.assertEqual(result["evidence"]["voice_context"]["state"], "potential_distraction")

    def test_uncertain_voice_does_not_suppress_existing_strong_intervention(self):
        controller = InterventionController()
        behavior = _strong_distraction({"available": True, "state": "uncertain", "confidence": 35})
        result = controller.recommend(behavior, {})
        self.assertTrue(result["should_intervene"])

    def test_voice_alone_does_not_trigger_intervention(self):
        controller = InterventionController()
        behavior = _focused_behavior({
            "available": True,
            "state": "potential_distraction",
            "confidence": 80,
        })
        behavior["focus_state"] = "neutral"
        behavior["ai_reasoning"] = {"state": "uncertain"}
        result = controller.recommend(behavior, {})
        self.assertFalse(result["should_intervene"])

    def test_one_switch_does_not_trigger_intervention(self):
        controller = InterventionController()
        behavior = _focused_behavior()
        behavior.update({
            "focus_state": "neutral",
            "app_switch_count": 1,
            "ai_reasoning": {"state": "uncertain"},
            "behavior_intelligence": {"pattern": "normal", "recent_switches": 1},
        })
        result = controller.recommend(behavior, {"available": True, "state": "moderate"})
        self.assertFalse(result["should_intervene"])

    def test_repeated_switching_uses_existing_elevated_prediction_gate(self):
        controller = InterventionController()
        behavior = _focused_behavior({"available": True, "state": "potential_distraction", "confidence": 75})
        behavior.update({
            "focus_state": "focused",
            "ai_reasoning": {"state": "possible_focus_loss"},
            "behavior_intelligence": {
                "pattern": "repeated_switching",
                "repeated_switching": {"detected": True},
                "recent_switches": 8,
            },
        })
        result = controller.recommend(behavior, {"available": True, "state": "elevated"})
        self.assertTrue(result["should_intervene"])
        self.assertEqual(result["type"], "deep_focus")

    def test_repeated_switching_and_current_distraction_can_use_existing_reset(self):
        controller = InterventionController()
        behavior = _strong_distraction()
        behavior["behavior_intelligence"].update({
            "pattern": "repeated_switching",
            "repeated_switching": {"detected": True, "count": 6},
            "recent_switches": 6,
        })
        result = controller.recommend(behavior, {})
        self.assertTrue(result["should_intervene"])
        self.assertEqual(result["type"], "reset")

    def test_repeated_recommendation_polling_claims_one_notification(self):
        controller = InterventionController()
        deduplicator = RecommendationNotificationDeduplicator()
        behavior = _strong_distraction()
        first = controller.recommend(behavior, {})
        second = controller.recommend(behavior, {})
        self.assertEqual(first["intervention_id"], second["intervention_id"])
        self.assertTrue(deduplicator.claim(first["intervention_id"]))
        self.assertFalse(deduplicator.claim(second["intervention_id"]))

    def test_dismissal_keeps_existing_cooldown_and_prevents_redelivery(self):
        controller = InterventionController()
        deduplicator = RecommendationNotificationDeduplicator()
        behavior = _strong_distraction()
        first = controller.recommend(behavior, {})
        self.assertTrue(deduplicator.claim(first["intervention_id"]))
        self.assertTrue(controller.dismiss(first["intervention_id"])["accepted"])
        again = controller.recommend(behavior, {})
        self.assertFalse(again["should_intervene"])
        self.assertGreater(again["cooldown_seconds"], 0)

    def test_evidence_disappearing_clears_active_recommendation(self):
        controller = InterventionController()
        deduplicator = RecommendationNotificationDeduplicator()
        first = controller.recommend(_strong_distraction(), {})
        self.assertTrue(deduplicator.claim(first["intervention_id"]))
        cleared = controller.recommend(_focused_behavior(), {"available": True, "state": "low"})
        self.assertFalse(cleared["should_intervene"])
        self.assertFalse(deduplicator.claim(first["intervention_id"]))

    def test_controller_restart_resets_in_memory_state(self):
        current = InterventionController()
        recommendation = current.recommend(_strong_distraction(), {})
        restarted = InterventionController()
        self.assertEqual(restarted.outcome_counts(), {})
        self.assertFalse(restarted.recommend(_focused_behavior(), {"state": "low"})["should_intervene"])
        new_delivery_state = RecommendationNotificationDeduplicator()
        self.assertTrue(new_delivery_state.claim(recommendation["intervention_id"]))

    def test_normal_focus_session_is_not_recorded_as_intervention_acceptance(self):
        controller = InterventionController()
        controller.recommend(_strong_distraction(), {})
        controller.recommend(
            _strong_distraction(),
            {},
            active_session={"id": 20, "session_type": "focus", "status": "active"},
        )
        self.assertEqual(controller.outcome_counts().get("accepted", 0), 0)

    def test_notification_content_is_generic_and_has_no_sensitive_inputs(self):
        self.assertEqual(NOTIFICATION_TITLE, "FocusAI")
        self.assertNotIn("PRIVATE WINDOW TITLE", NOTIFICATION_MESSAGE)
        self.assertNotIn("private voice transcript", NOTIFICATION_MESSAGE)

    def test_delivery_requires_fresh_strong_recommendation_and_is_once_only(self):
        deduplicator = RecommendationNotificationDeduplicator()
        notify = Mock(return_value=True)
        recommendation = {
            "should_intervene": True,
            "type": "reset",
            "intervention_id": 51,
        }
        self.assertFalse(notify_recommendation_once(recommendation, False, deduplicator, notify))
        self.assertFalse(notify_recommendation_once({**recommendation, "type": "break"}, True, deduplicator, notify))
        self.assertTrue(notify_recommendation_once(recommendation, True, deduplicator, notify))
        self.assertFalse(notify_recommendation_once(recommendation, True, deduplicator, notify))
        notify.assert_called_once_with()

    def test_windows_balloon_uses_only_generic_content(self):
        import sys
        import desktop_notifications

        fake_gui = SimpleNamespace(
            WNDCLASS=lambda: SimpleNamespace(),
            RegisterClass=Mock(),
            CreateWindow=Mock(return_value=123),
            LoadIcon=Mock(return_value=456),
            NIF_ICON=2,
            NIF_TIP=4,
            NIF_INFO=16,
            NIIF_INFO=1,
            NIM_ADD=0,
            NIM_DELETE=2,
            Shell_NotifyIcon=Mock(),
            DestroyWindow=Mock(),
        )
        fake_con = SimpleNamespace(IDI_INFORMATION=101)
        fake_api = SimpleNamespace(GetModuleHandle=Mock(return_value=789))
        modules = {
            "win32gui": fake_gui,
            "win32con": fake_con,
            "win32api": fake_api,
        }
        with patch.object(desktop_notifications.os, "name", "nt"), \
                patch.dict(sys.modules, modules), \
                patch.object(desktop_notifications, "_window_class_registered", False), \
                patch.object(desktop_notifications.time, "sleep"):
            desktop_notifications._display_windows_balloon()

        add_call = fake_gui.Shell_NotifyIcon.call_args_list[0]
        notification_data = add_call.args[1]
        self.assertEqual(notification_data[8], NOTIFICATION_MESSAGE)
        self.assertEqual(notification_data[10], NOTIFICATION_TITLE)
        self.assertNotIn("PRIVATE WINDOW TITLE", str(notification_data))
        self.assertEqual(fake_gui.Shell_NotifyIcon.call_args_list[-1].args[0], 2)


if __name__ == "__main__":
    unittest.main()
