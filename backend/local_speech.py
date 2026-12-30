"""Speech recognition that runs entirely on this PC.

Audio is held in memory between Start and Stop, turned into text, then dropped.
It is never written to disk or sent anywhere.
"""

import logging
import os
import re
import sys
import threading
import time
from pathlib import Path

from flask import jsonify

try:
    import numpy as np
    import sounddevice
    from pywhispercpp.model import Model
except (ImportError, OSError):
    # The web-only version works without these; it uses the browser instead.
    np = sounddevice = Model = None

SAMPLE_RATE = 16000
MAX_SECONDS = 120
MIN_SECONDS = 0.4
ABANDONED_SECONDS = 15
MODEL_NAME = "ggml-base.en-q5_1.bin"

logger = logging.getLogger("focusai")


class SpeechError(Exception):
    """A problem the user can read and act on."""


def model_path():
    candidates = [
        os.environ.get("FOCUSAI_SPEECH_MODEL"),
        Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "models" / MODEL_NAME,
        Path(os.environ.get("LOCALAPPDATA", "")) / "FocusAI-build" / "models" / MODEL_NAME,
    ]
    return next((Path(item) for item in candidates if item and Path(item).is_file()), None)


def clean_transcript(parts):
    """Join segments and drop Whisper's notes such as [BLANK_AUDIO] or (typing)."""
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*", " ", " ".join(parts))
    text = re.sub(r"\s+", " ", text).strip()
    return text if re.search(r"\w", text) else ""


class Dictation:
    def __init__(self, open_stream=None, transcribe=None):
        self._lock = threading.Lock()
        self._model_lock = threading.Lock()
        self._model = None
        self._open_stream = open_stream or self._open_microphone
        self._transcribe = transcribe or self._run_whisper
        self._stream = None
        self._blocks = []
        self._samples = 0
        self._level = 0.0
        self._last_seen = 0.0

    @staticmethod
    def available():
        return Model is not None and model_path() is not None

    def _open_microphone(self, callback):
        stream = sounddevice.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=callback,
        )
        stream.start()
        return stream

    def _run_whisper(self, audio):
        with self._model_lock:
            if self._model is None:
                self._model = Model(
                    str(model_path()), n_threads=max(2, min(6, (os.cpu_count() or 4) - 2)),
                    print_progress=False, print_realtime=False,
                )
            # Whisper reads 30 seconds (1500 steps) at a time; short speech needs far less.
            steps = min(1500, max(768, int(len(audio) / SAMPLE_RATE * 50) + 128))
            return [segment.text for segment in self._model.transcribe(
                audio, language="en", audio_ctx=steps,
            )]

    def _on_audio(self, data, _frames, _time, _status):
        if self._samples < MAX_SECONDS * SAMPLE_RATE:
            block = data[:, 0].copy()
            self._blocks.append(block)
            self._samples += len(block)
            self._level = float(np.sqrt(np.mean(block ** 2)))

    def _take(self):
        """Close the microphone and return what was heard, keeping no copy."""
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
            finally:
                stream.close()
        blocks, self._blocks = self._blocks, []
        self._samples, self._level = 0, 0.0
        return np.concatenate(blocks) if blocks else np.zeros(0, dtype="float32")

    def _close_if_abandoned(self, stream):
        """Never keep listening after the page asking for it has gone."""
        while True:
            time.sleep(1)
            with self._lock:
                if self._stream is not stream:
                    return
                if time.monotonic() - self._last_seen > ABANDONED_SECONDS:
                    self._take()
                    return

    def start(self):
        with self._lock:
            if self._stream is not None:
                self._take()
            self._last_seen = time.monotonic()
            try:
                self._stream = self._open_stream(self._on_audio)
            except Exception as error:
                logger.warning("The microphone could not be opened: %s", type(error).__name__)
                raise SpeechError(
                    "Your microphone could not be opened. Check that one is connected and that "
                    "Windows Settings > Privacy & security > Microphone allows desktop apps."
                ) from error
            threading.Thread(target=self._close_if_abandoned, args=(self._stream,), daemon=True).start()

    def status(self):
        with self._lock:
            self._last_seen = time.monotonic()
            seconds = self._samples / SAMPLE_RATE
            return {
                "available": self.available(),
                "listening": self._stream is not None,
                "seconds": round(seconds, 1),
                "level": round(self._level, 4),
                "full": seconds >= MAX_SECONDS,
            }

    def cancel(self):
        with self._lock:
            self._take()

    def stop(self):
        with self._lock:
            if self._stream is None:
                raise SpeechError("Nothing was being recorded. Press Start and try again.")
            audio = self._take()
        if len(audio) < MIN_SECONDS * SAMPLE_RATE:
            raise SpeechError("That was too short to hear. Press Start, speak, then press Stop.")
        if not np.any(audio):
            raise SpeechError(
                "Your microphone sent only silence. Check that it isn't muted and that Windows "
                "Settings > Privacy & security > Microphone allows desktop apps."
            )
        try:
            text = clean_transcript(self._transcribe(audio))
        except Exception as error:
            logger.warning("Speech could not be recognised: %s", type(error).__name__)
            raise SpeechError("Your speech could not be turned into text. Please try again.") from error
        if not text:
            raise SpeechError("No words were heard. Move closer to the microphone and try again.")
        return text


dictation = Dictation()


def register_speech_routes(app):
    def attempt(action):
        if not dictation.available():
            return jsonify({"error": "On-device speech is not installed."}), 503
        try:
            return jsonify(action())
        except SpeechError as error:
            return jsonify({"error": str(error)}), 422

    @app.get("/api/voice/dictation")
    def dictation_status():
        return jsonify(dictation.status())

    @app.post("/api/voice/dictation/start")
    def dictation_start():
        return attempt(lambda: dictation.start() or {"listening": True})

    @app.post("/api/voice/dictation/stop")
    def dictation_stop():
        return attempt(lambda: {"text": dictation.stop()})

    @app.post("/api/voice/dictation/cancel")
    def dictation_cancel():
        return attempt(lambda: dictation.cancel() or {"listening": False})
