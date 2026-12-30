import unittest
from unittest import mock

import local_speech
from local_speech import Dictation, SpeechError, clean_transcript

np = local_speech.np


class FakeStream:
    closed = False

    def stop(self):
        pass

    def close(self):
        self.closed = True


class TranscriptTests(unittest.TestCase):
    def test_whisper_notes_are_removed(self):
        self.assertEqual(clean_transcript([" Writing my", " report. [BLANK_AUDIO]"]), "Writing my report.")
        self.assertEqual(clean_transcript(["(keyboard clicking)", " ..."]), "")


@unittest.skipIf(np is None, "on-device speech packages are not installed")
class DictationTests(unittest.TestCase):
    def setUp(self):
        self.heard = []
        self.stream = FakeStream()

        def open_stream(callback):
            self.callback = callback
            return self.stream

        def transcribe(audio):
            self.heard.append(len(audio))
            return ["hello there"]

        self.dictation = Dictation(open_stream, transcribe)

    def speak(self, seconds, value=0.1):
        block = np.full((int(seconds * 16000), 1), value, dtype="float32")
        self.callback(block, len(block), None, None)

    def test_records_only_between_start_and_stop(self):
        self.dictation.start()
        self.speak(1)
        self.assertTrue(self.dictation.status()["listening"])
        self.assertEqual(self.dictation.stop(), "hello there")
        self.assertEqual(self.heard, [16000])
        self.assertTrue(self.stream.closed)
        self.assertEqual(self.dictation._blocks, [])
        with self.assertRaises(SpeechError):
            self.dictation.stop()

    def test_silence_and_short_audio_are_not_transcribed(self):
        for seconds, value in ((0.1, 0.1), (1, 0)):
            self.dictation.start()
            self.speak(seconds, value)
            with self.assertRaises(SpeechError):
                self.dictation.stop()
        self.assertEqual(self.heard, [])

    def test_length_is_limited(self):
        with mock.patch.object(local_speech, "MAX_SECONDS", 1):
            self.dictation.start()
            for _ in range(5):
                self.speak(1)
            self.assertTrue(self.dictation.status()["full"])
            self.dictation.stop()
        self.assertEqual(self.heard, [16000])

    def test_microphone_closes_when_the_page_goes_away(self):
        with mock.patch.object(local_speech, "ABANDONED_SECONDS", -1), \
                mock.patch.object(local_speech.time, "sleep"):
            self.dictation.start()
            self.dictation._close_if_abandoned(self.dictation._stream)
        self.assertTrue(self.stream.closed)
        self.assertFalse(self.dictation.status()["listening"])

    def test_missing_microphone_is_explained(self):
        def fail(_callback):
            raise OSError("no device")

        with self.assertRaisesRegex(SpeechError, "could not be opened"), self.assertLogs("focusai"):
            Dictation(fail).start()


class RouteTests(unittest.TestCase):
    def test_routes_report_when_speech_is_not_installed(self):
        import main
        client = main.app.test_client()
        with mock.patch.object(Dictation, "available", staticmethod(lambda: False)):
            self.assertFalse(client.get("/api/voice/dictation").get_json()["available"])
            self.assertEqual(client.post("/api/voice/dictation/start", json={}).status_code, 503)


if __name__ == "__main__":
    unittest.main()
