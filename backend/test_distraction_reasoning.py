import unittest
from datetime import datetime, timedelta

from browser_context import BROWSER_CONTEXT_TTL_SECONDS
from reasoning_engine import generate_ai_reasoning
from voice_evidence import VoiceEvidenceStore


def _behavior(
    *,
    focus_state="focused",
    pattern="normal",
    confidence=0,
    recent_switches=0,
    intelligence_reasons=None,
    extra_intelligence=None,
):
    intelligence = {
        "pattern": pattern,
        "confidence": confidence,
        "recent_switches": recent_switches,
        "reasons": intelligence_reasons or [],
    }
    if extra_intelligence:
        intelligence.update(extra_intelligence)
    return {
        "status": "active",
        "process": "Code.exe",
        "title": "private title omitted from reasoning",
        "focus_state": focus_state,
        "focus_score": 82,
        "session_duration": 180,
        "app_switch_count": recent_switches,
        "focus_reasons": [],
        "distraction_intelligence": {
            "level": "none",
            "score": 0,
            "reasons": [],
        },
        "behavior_intelligence": intelligence,
        "features": {},
    }


class ConservativeSwitchReasoningTests(unittest.TestCase):
    def test_single_brief_focus_interruption_does_not_mark_focus_lost(self):
        behavior = _behavior(
            pattern="focus_interruption",
            confidence=100,
            recent_switches=1,
            intelligence_reasons=["Your focused activity was interrupted by another activity."],
            extra_intelligence={
                "focus_interruption": {"detected": True, "count": 1},
            },
        )

        result = generate_ai_reasoning(behavior)

        self.assertEqual(result["state"], "focused")
        self.assertLess(result["confidence"], 70)
        self.assertTrue(any("switching alone" in reason for reason in result["reasons"]))

    def test_repeated_editor_browser_workflow_is_not_automatically_focus_loss(self):
        behavior = _behavior(
            pattern="repeated_switching",
            confidence=100,
            recent_switches=6,
            intelligence_reasons=[
                "You've repeatedly switched between Code.exe and chrome.exe."
            ],
            extra_intelligence={
                "repeated_switching": {
                    "detected": True,
                    "count": 3,
                    "apps": ["Code.exe", "chrome.exe"],
                },
            },
        )

        result = generate_ai_reasoning(behavior)

        self.assertEqual(result["state"], "focused")
        self.assertLess(result["confidence"], 70)
        self.assertTrue(any("switching alone" in reason for reason in result["reasons"]))

    def test_switching_supports_an_existing_current_distraction_assessment(self):
        behavior = _behavior(
            focus_state="distracted",
            pattern="repeated_switching",
            confidence=80,
            recent_switches=7,
            intelligence_reasons=[
                "You've repeatedly switched between chrome.exe and Discord.exe."
            ],
            extra_intelligence={
                "repeated_switching": {
                    "detected": True,
                    "count": 4,
                    "apps": ["chrome.exe", "Discord.exe"],
                },
            },
        )
        behavior["distraction_intelligence"] = {
            "level": "medium",
            "score": 45,
            "reasons": ["The current activity has supporting distraction signals."],
        }

        result = generate_ai_reasoning(
            behavior,
            user_session={
                "status": "active",
                "session_type": "focus",
                "started_at": datetime.now().isoformat(),
            },
        )

        self.assertEqual(result["state"], "possible_distraction")
        self.assertTrue(any("repeatedly switched" in reason for reason in result["reasons"]))
        self.assertTrue(result["signals"]["manual_session"]["active"])

    def test_repeated_distraction_classifications_can_support_possible_focus_loss(self):
        behavior = _behavior(
            pattern="meaningful_distraction",
            confidence=70,
            extra_intelligence={
                "meaningful_distraction": {"detected": True, "count": 2},
            },
        )

        result = generate_ai_reasoning(behavior)

        self.assertEqual(result["state"], "possible_focus_loss")

    def test_switching_only_cannot_create_high_confidence_assessment(self):
        behavior = _behavior(
            pattern="rapid_switching",
            confidence=100,
            recent_switches=8,
            extra_intelligence={
                "rapid_switching": {"detected": True, "count": 8},
            },
        )

        result = generate_ai_reasoning(behavior)

        self.assertEqual(result["state"], "focused")
        self.assertLess(result["confidence"], 70)


class ReasoningFreshnessAndAvailabilityTests(unittest.TestCase):
    def test_stale_browser_context_is_ignored(self):
        now = datetime(2026, 1, 1, 12, 0, 0)
        behavior = _behavior()
        behavior["browser_context"] = {
            "available": True,
            "category": "social_media",
            "context_state": "potential_distraction",
            "confidence": 70,
            "observed_at": (
                now - timedelta(seconds=BROWSER_CONTEXT_TTL_SECONDS + 1)
            ).isoformat(),
        }

        result = generate_ai_reasoning(behavior, now=now)

        self.assertFalse(result["signals"]["browser_context"]["available"])
        self.assertEqual(result["state"], "focused")

    def test_expired_voice_store_signal_is_not_passed_to_reasoning(self):
        store = VoiceEvidenceStore(ttl_seconds=120)
        store.update(
            {"state": "potential_distraction", "confidence": 90},
            monotonic_now=10,
        )
        expired = store.get(monotonic_now=131)

        result = generate_ai_reasoning(_behavior(), voice_evidence=expired)

        self.assertFalse(result["signals"]["voice_context"]["available"])
        self.assertEqual(result["state"], "focused")

    def test_paused_or_stale_activity_is_uncertain_despite_switch_history(self):
        for status in ("paused", "stale", "unavailable"):
            with self.subTest(status=status):
                result = generate_ai_reasoning(
                    _behavior(
                        pattern="rapid_switching",
                        confidence=100,
                        recent_switches=8,
                        extra_intelligence={
                            "rapid_switching": {"detected": True, "count": 8},
                        },
                    ) | {"status": status}
                )

                self.assertEqual(result["state"], "uncertain")
                self.assertLessEqual(result["confidence"], 39)

    def test_reasoning_response_contract_and_privacy_remain_compatible(self):
        result = generate_ai_reasoning(_behavior())

        self.assertEqual(
            set(result),
            {"state", "confidence", "confidence_level", "summary", "reasons", "signals"},
        )
        self.assertIn(result["state"], {
            "focused", "possible_distraction", "possible_focus_loss", "uncertain"
        })
        self.assertNotIn("private title", str(result))
        self.assertIn("app_switches", result["signals"])


if __name__ == "__main__":
    unittest.main()
