"""Short-lived in-memory cache for analyzed voice signals only."""

from copy import deepcopy
from datetime import datetime
import threading
import time


VOICE_EVIDENCE_TTL_SECONDS = 120
VOICE_STATES = {
    "work_study",
    "personal_social",
    "potential_distraction",
    "uncertain",
}


class VoiceEvidenceStore:
    """Retain only structured classification metadata, never transcript text."""

    def __init__(self, ttl_seconds=VOICE_EVIDENCE_TTL_SECONDS):
        self._ttl_seconds = max(0, int(ttl_seconds))
        self._lock = threading.Lock()
        self._evidence = None
        self._expires_at = None

    def update(self, analysis, now=None, monotonic_now=None):
        if not isinstance(analysis, dict):
            return False
        state = analysis.get("state")
        if state not in VOICE_STATES:
            return False
        try:
            confidence = max(0, min(100, int(analysis.get("confidence"))))
        except (TypeError, ValueError, OverflowError):
            return False

        evidence = {
            "state": state,
            "confidence": confidence,
            "timestamp": (now or datetime.now()).isoformat(timespec="seconds"),
            "available": True,
        }
        expires_at = (time.monotonic() if monotonic_now is None else monotonic_now)
        expires_at += self._ttl_seconds
        with self._lock:
            self._evidence = evidence
            self._expires_at = expires_at
        return True

    def get(self, monotonic_now=None):
        current_time = time.monotonic() if monotonic_now is None else monotonic_now
        with self._lock:
            if not self._evidence or current_time >= self._expires_at:
                self._evidence = None
                self._expires_at = None
                return {"available": False}
            return deepcopy(self._evidence)

    def clear(self):
        """Remove the short-lived activity-derived signal immediately."""
        with self._lock:
            self._evidence = None
            self._expires_at = None
