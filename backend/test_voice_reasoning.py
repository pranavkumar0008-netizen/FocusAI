import unittest

from voice_reasoning import (
    MAX_VOICE_TEXT_LENGTH,
    VoiceTextValidationError,
    analyze_voice_context,
)


class VoiceReasoningTests(unittest.TestCase):
    def test_debugging_python_project_is_work_study(self):
        result = analyze_voice_context("I am debugging my Python project.")
        self.assertEqual(result["state"], "work_study")

    def test_studying_svm_for_exam_is_work_study(self):
        result = analyze_voice_context("I need to study SVM for tomorrow's exam.")
        self.assertEqual(result["state"], "work_study")

    def test_movie_conversation_is_personal_or_social(self):
        result = analyze_voice_context("Did you watch that movie yesterday?")
        self.assertEqual(result["state"], "personal_social")

    def test_game_plan_is_personal_or_potential_distraction(self):
        result = analyze_voice_context("Let's play a game tonight.")
        self.assertIn(result["state"], {"personal_social", "potential_distraction"})

    def test_game_engine_project_is_work_study(self):
        result = analyze_voice_context(
            "I am researching game engines for my software project."
        )
        self.assertEqual(result["state"], "work_study")

    def test_ambiguous_text_is_uncertain(self):
        result = analyze_voice_context("Maybe we can talk about it later.")
        self.assertEqual(result["state"], "uncertain")

    def test_empty_text_is_rejected(self):
        with self.assertRaises(VoiceTextValidationError):
            analyze_voice_context("  ")

    def test_long_text_is_rejected(self):
        with self.assertRaises(VoiceTextValidationError):
            analyze_voice_context("x" * (MAX_VOICE_TEXT_LENGTH + 1))

    def test_classification_is_deterministic_and_does_not_echo_transcript(self):
        text = "I am debugging my Python project."
        first = analyze_voice_context(text)
        second = analyze_voice_context(text)
        self.assertEqual(first, second)
        self.assertNotIn(text, str(first))

    def test_explicit_distraction_signals_are_cautious(self):
        result = analyze_voice_context("I kept scrolling Instagram for hours.")
        self.assertEqual(result["state"], "potential_distraction")
        self.assertIn("does not establish", result["reasons"][1])


if __name__ == "__main__":
    unittest.main()
