"""Paired phones: pairing codes, access tokens, and uploaded usage records."""

from datetime import datetime, timedelta
import hashlib
import re
import secrets
import threading
import time
import uuid

from database import get_active_user_session, get_connection
from focus_engine import classify_mobile_app
from trends import merge_segments


PAIRING_CODE_TTL_SECONDS = 5 * 60
MAX_PAIRING_ATTEMPTS = 5
MAX_RECORDS_PER_UPLOAD = 500
MAX_USAGE_SECONDS = 24 * 60 * 60
_PACKAGE = re.compile(r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*$")


class DeviceValidationError(ValueError):
    """Raised for invalid phone data; the message is safe to return."""


def _hash_token(token):
    # Tokens are 256-bit random values, so a plain digest is sufficient.
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class PairingCodes:
    """Hold one short-lived, single-use code shown as a QR on the desktop."""

    def __init__(self):
        self._lock = threading.Lock()
        self._code = None
        self._expires = 0
        self._attempts = 0

    def create(self):
        with self._lock:
            self._code = secrets.token_urlsafe(24)
            self._expires = time.monotonic() + PAIRING_CODE_TTL_SECONDS
            self._attempts = 0
            return self._code

    def cancel(self):
        with self._lock:
            self._code = None

    def redeem(self, code):
        with self._lock:
            if self._code is None or time.monotonic() >= self._expires:
                self._code = None
                return False
            if isinstance(code, str) and secrets.compare_digest(
                code.encode("utf-8"), self._code.encode("utf-8")
            ):
                self._code = None
                return True
            self._attempts += 1
            if self._attempts >= MAX_PAIRING_ATTEMPTS:
                self._code = None
            return False


pairing_codes = PairingCodes()


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _clean_text(value, limit):
    if not isinstance(value, str):
        return ""
    return "".join(char for char in value if char.isprintable()).strip()[:limit]


def register_device(name):
    name = _clean_text(name, 60)
    if not name:
        raise DeviceValidationError("A device name is required.")
    device_id = str(uuid.uuid4())
    token = secrets.token_urlsafe(32)
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO devices (id, name, token_hash, paired_at) VALUES (?, ?, ?, ?)",
            (device_id, name, _hash_token(token), _now()),
        )
        conn.commit()
    finally:
        conn.close()
    return device_id, token


def authenticate_device(token):
    if not isinstance(token, str) or not token:
        return None
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id, name FROM devices WHERE token_hash = ?", (_hash_token(token),)
        ).fetchone()
        if not row:
            return None
        conn.execute(
            "UPDATE devices SET last_seen_at = ? WHERE id = ?", (_now(), row["id"])
        )
        conn.commit()
        return dict(row)
    finally:
        conn.close()


def list_devices():
    conn = get_connection()
    try:
        return [dict(row) for row in conn.execute(
            "SELECT id, name, paired_at, last_seen_at FROM devices ORDER BY paired_at"
        ).fetchall()]
    finally:
        conn.close()


def remove_device(device_id):
    """Revoke a phone and delete the usage it uploaded."""
    conn = get_connection()
    try:
        cursor = conn.execute("DELETE FROM devices WHERE id = ?", (device_id,))
        conn.commit()
        return cursor.rowcount == 1
    finally:
        conn.close()


def _validate_record(record, now_ms):
    if not isinstance(record, dict):
        raise DeviceValidationError("Each usage record must be an object.")
    record_id = record.get("id")
    package = record.get("package")
    started = record.get("started_at_ms")
    duration = record.get("duration_seconds")
    if not isinstance(record_id, str) or not 1 <= len(record_id) <= 100:
        raise DeviceValidationError("A usage record has an invalid ID.")
    if (
        not isinstance(package, str) or len(package) > 200
        or not _PACKAGE.fullmatch(package)
    ):
        raise DeviceValidationError("A usage record has an invalid app.")
    if type(started) is not int or type(duration) is not int:
        raise DeviceValidationError("A usage record has an invalid time.")
    # Allow small clock differences between the two devices.
    if (
        not 0 < duration <= MAX_USAGE_SECONDS
        or started <= 0
        or started + duration * 1000 > now_ms + 10 * 60 * 1000
    ):
        raise DeviceValidationError("A usage record has an invalid time.")
    label = _clean_text(record.get("label"), 80) or package
    return record_id, package, label, started, duration


def save_usage(device_id, records, now_ms=None):
    """Store an upload once; repeating it after a lost reply is harmless."""
    if not isinstance(records, list) or len(records) > MAX_RECORDS_PER_UPLOAD:
        raise DeviceValidationError(
            f"Send a list of at most {MAX_RECORDS_PER_UPLOAD} usage records."
        )
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    rows = [(device_id, *_validate_record(record, now_ms)) for record in records]
    conn = get_connection()
    try:
        conn.executemany(
            "INSERT INTO mobile_usage (device_id, record_id, package, app_label, "
            "started_at_ms, duration_seconds) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(device_id, record_id) DO UPDATE SET "
            "duration_seconds = MAX(duration_seconds, excluded.duration_seconds)",
            rows,
        )
        conn.commit()
    finally:
        conn.close()
    return len(rows)


def _focus_intervals(conn, start, now):
    """Return today's focus sessions as (start_ms, end_ms) pairs."""
    intervals = []
    for row in conn.execute(
        "SELECT started_at, finished_at, ends_at FROM user_sessions "
        "WHERE session_type = 'focus' AND started_at >= ?",
        (start.isoformat(timespec="seconds"),),
    ).fetchall():
        begin = datetime.fromisoformat(row["started_at"])
        end = datetime.fromisoformat(row["finished_at"] or row["ends_at"])
        intervals.append((
            int(begin.timestamp() * 1000), int(min(end, now).timestamp() * 1000)
        ))
    return intervals


def get_mobile_summary(now=None):
    """Summarize today's phone use, including use during focus sessions."""
    now = now or datetime.now()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start_ms = int(start.timestamp() * 1000)
    end_ms = int((start + timedelta(days=1)).timestamp() * 1000)
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT package, app_label, started_at_ms, duration_seconds "
            "FROM mobile_usage WHERE started_at_ms + duration_seconds * 1000 > ? "
            "AND started_at_ms < ? ORDER BY started_at_ms",
            (start_ms, end_ms),
        ).fetchall()
        intervals = _focus_intervals(conn, start, now)
    finally:
        conn.close()

    apps = {}
    totals = {"focused": 0, "neutral": 0, "distracted": 0}
    during_seconds = 0
    segments = []
    during_opens = 0
    for row in rows:
        begin = max(row["started_at_ms"], start_ms)
        finish = min(row["started_at_ms"] + row["duration_seconds"] * 1000, end_ms)
        seconds = (finish - begin) // 1000
        state = classify_mobile_app(row["package"], row["app_label"])
        totals[state] += seconds
        segments.append({
            "state": state,
            "start_minute": round((begin - start_ms) / 60000, 1),
            "end_minute": round((finish - start_ms) / 60000, 1),
        })
        app = apps.setdefault(row["package"], {
            "package": row["package"], "label": row["app_label"],
            "state": state, "seconds": 0,
        })
        app["seconds"] += seconds
        overlap = sum(
            max(0, min(finish, focus_end) - max(begin, focus_start))
            for focus_start, focus_end in intervals
        ) // 1000
        if overlap > 0:
            during_opens += 1
            during_seconds += overlap
    return {
        "available": bool(rows),
        "total_seconds": sum(totals.values()),
        "focused_seconds": totals["focused"],
        "neutral_seconds": totals["neutral"],
        "distracted_seconds": totals["distracted"],
        "top_apps": sorted(apps.values(), key=lambda app: -app["seconds"])[:8],
        "segments": merge_segments(segments),
        "during_focus": {
            "sessions": len(intervals),
            "opens": during_opens,
            "seconds": during_seconds,
        },
    }


def session_for_phone():
    """Return the active timer with timezone-free times."""
    session = get_active_user_session()
    if not session:
        return None
    ends_at = datetime.fromisoformat(session["ends_at"])
    return {
        "id": session["id"],
        "type": session["session_type"],
        # Lets the phone count down correctly when the two clocks differ.
        "remaining_ms": max(0, int((ends_at - datetime.now()).total_seconds() * 1000)),
        "started_at_ms": int(
            datetime.fromisoformat(session["started_at"]).timestamp() * 1000
        ),
        "ends_at_ms": int(ends_at.timestamp() * 1000),
    }
