import copy
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path

from baseline import (
    get_activity_history,
    build_sessions,
    get_valid_duration,
)

from focus_engine import (
    STATES,
    classify_activity,
    custom_rules_version,
    set_custom_rules,
)
from database_path import (
    database_path_without_migration,
    resolve_database_path,
)


DEFAULT_ACTIVITY_RETENTION_DAYS = 90
ACTIVITY_RETENTION_OPTIONS = (30, 90, 180, 365)
DEFAULT_FOCUS_DURATION_MINUTES = 25
FOCUS_DURATION_OPTIONS = (25, 45, 60)
SQLITE_TIMEOUT_SECONDS = 5.0
SQLITE_BUSY_TIMEOUT_MS = 5000
SCHEMA_VERSION = 2
# The collector writes about once per second. A larger gap means the PC slept
# or observation stalled, so that time must not be counted as activity.
MAX_OBSERVATION_GAP_SECONDS = 30

EXPORT_ACTIVITY_FIELDS = (
    "id", "process", "start_time", "end_time", "duration_seconds",
)
EXPORT_SESSION_FIELDS = (
    "id", "session_type", "duration_seconds", "planned_duration_seconds",
    "actual_duration_seconds", "started_at", "ends_at", "finished_at",
    "status", "deep_focus_metrics_available", "deep_focus_observed_seconds",
    "deep_focus_observation_coverage", "deep_focus_metrics_complete",
    "deep_focus_focused_seconds", "deep_focus_distracted_seconds",
    "deep_focus_distraction_count", "deep_focus_interruptions",
    "deep_focus_switch_count", "deep_focus_switch_count_complete",
)


def get_privacy_export_records():
    """Read the approved export fields from the existing DB without side effects."""
    database_path = database_path_without_migration()
    if not database_path.is_file():
        return {"activity_records": [], "user_sessions": [], "mobile_usage": []}

    uri = database_path.as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=SQLITE_TIMEOUT_SECONDS)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(f"PRAGMA busy_timeout = {SQLITE_BUSY_TIMEOUT_MS}")
        conn.execute("PRAGMA query_only = ON")
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        if not {"activity_log", "user_sessions"}.issubset(tables):
            raise sqlite3.DatabaseError("Required export tables are unavailable.")

        activity_columns = ", ".join(f'"{field}"' for field in EXPORT_ACTIVITY_FIELDS)
        session_columns = ", ".join(f'"{field}"' for field in EXPORT_SESSION_FIELDS)
        activity_rows = conn.execute(
            f"SELECT {activity_columns} FROM activity_log ORDER BY id ASC"
        ).fetchall()
        session_rows = conn.execute(
            f"SELECT {session_columns} FROM user_sessions ORDER BY id ASC"
        ).fetchall()
        mobile_rows = conn.execute(
            "SELECT record_id, device_id, package, app_label, started_at_ms, "
            "duration_seconds FROM mobile_usage ORDER BY started_at_ms, record_id"
        ).fetchall() if "mobile_usage" in tables else []
        return {
            "mobile_usage": [dict(row) for row in mobile_rows],
            "activity_records": [
                {field: row[field] for field in EXPORT_ACTIVITY_FIELDS}
                for row in activity_rows
            ],
            "user_sessions": [
                {field: row[field] for field in EXPORT_SESSION_FIELDS}
                for row in session_rows
            ],
        }
    finally:
        conn.close()


# ============================================================
# DATABASE CONNECTION
# ============================================================

def get_connection():

    database_path = resolve_database_path()
    Path(database_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(database_path), timeout=SQLITE_TIMEOUT_SECONDS)

    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {SQLITE_BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA foreign_keys = ON")

    return conn


# ============================================================
# INITIALIZE DATABASE
# ============================================================

def init_database():

    conn = get_connection()
    try:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.OperationalError:
            # Fall back to the default journal mode on filesystems that disallow WAL.
            pass

        conn.execute("""
        CREATE TABLE IF NOT EXISTS activity_log (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            process TEXT NOT NULL,

            window_title TEXT,

            start_time TEXT NOT NULL,

            end_time TEXT,

            duration_seconds INTEGER DEFAULT 0

        )
        """)

        conn.execute("""
        CREATE TABLE IF NOT EXISTS user_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_type TEXT NOT NULL,
            duration_seconds INTEGER NOT NULL,
            started_at TEXT NOT NULL,
            ends_at TEXT NOT NULL,
            finished_at TEXT,
            status TEXT NOT NULL,
            planned_duration_seconds INTEGER,
            actual_duration_seconds INTEGER,
            deep_focus_metrics_available INTEGER,
            deep_focus_observed_seconds INTEGER,
            deep_focus_observation_coverage REAL,
            deep_focus_metrics_complete INTEGER,
            deep_focus_focused_seconds INTEGER,
            deep_focus_distracted_seconds INTEGER,
            deep_focus_distraction_count INTEGER,
            deep_focus_interruptions INTEGER,
            deep_focus_switch_count INTEGER,
            deep_focus_switch_count_complete INTEGER
        )
        """)

        conn.execute("""
        CREATE TABLE IF NOT EXISTS privacy_preferences (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            monitoring_enabled INTEGER NOT NULL DEFAULT 0,
            activity_retention_days INTEGER NOT NULL DEFAULT 90,
            default_focus_duration_minutes INTEGER NOT NULL DEFAULT 25
        )
        """)

        preference_columns = {
            row["name"]
            for row in conn.execute(
                "PRAGMA table_info(privacy_preferences)"
            ).fetchall()
        }
        if "monitoring_enabled" not in preference_columns:
            conn.execute(
                "ALTER TABLE privacy_preferences ADD COLUMN monitoring_enabled INTEGER NOT NULL DEFAULT 0"
            )
        if "activity_retention_days" not in preference_columns:
            conn.execute(
                "ALTER TABLE privacy_preferences ADD COLUMN activity_retention_days INTEGER NOT NULL DEFAULT 90"
            )
        if "default_focus_duration_minutes" not in preference_columns:
            conn.execute(
                "ALTER TABLE privacy_preferences ADD COLUMN default_focus_duration_minutes INTEGER NOT NULL DEFAULT 25"
            )
        conn.execute("""
        INSERT OR IGNORE INTO privacy_preferences
            (id, monitoring_enabled, activity_retention_days, default_focus_duration_minutes)
        VALUES (1, 0, ?, ?)
        """, (DEFAULT_ACTIVITY_RETENTION_DAYS, DEFAULT_FOCUS_DURATION_MINUTES))

        # Keep existing databases compatible and make this migration
        # safe to run every time the backend starts.
        user_session_columns = {
            row["name"]
            for row in conn.execute(
                "PRAGMA table_info(user_sessions)"
            ).fetchall()
        }

        if "planned_duration_seconds" not in user_session_columns:
            conn.execute("""
            ALTER TABLE user_sessions
            ADD COLUMN planned_duration_seconds INTEGER
            """)

        if "actual_duration_seconds" not in user_session_columns:
            conn.execute("""
            ALTER TABLE user_sessions
            ADD COLUMN actual_duration_seconds INTEGER
            """)

        deep_focus_columns = {
            "deep_focus_metrics_available": "INTEGER",
            "deep_focus_observed_seconds": "INTEGER",
            "deep_focus_observation_coverage": "REAL",
            "deep_focus_metrics_complete": "INTEGER",
            "deep_focus_focused_seconds": "INTEGER",
            "deep_focus_distracted_seconds": "INTEGER",
            "deep_focus_distraction_count": "INTEGER",
            "deep_focus_interruptions": "INTEGER",
            "deep_focus_switch_count": "INTEGER",
            "deep_focus_switch_count_complete": "INTEGER",
        }
        for column, column_type in deep_focus_columns.items():
            if column not in user_session_columns:
                conn.execute(
                    f"ALTER TABLE user_sessions ADD COLUMN {column} {column_type}"
                )

        conn.execute("""
        UPDATE user_sessions
        SET planned_duration_seconds = duration_seconds
        WHERE planned_duration_seconds IS NULL
        """)

        conn.execute("""
        UPDATE user_sessions
        SET actual_duration_seconds = CASE
            WHEN status = 'completed'
                THEN COALESCE(planned_duration_seconds, duration_seconds, 0)
            WHEN finished_at IS NOT NULL
                THEN MAX(0, CAST(
                    (julianday(finished_at) - julianday(started_at)) * 86400
                    AS INTEGER
                ))
            ELSE NULL
        END
        WHERE actual_duration_seconds IS NULL
          AND status != 'active'
        """)

        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_activity_log_start_time "
            "ON activity_log (start_time)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_activity_log_end_time "
            "ON activity_log (end_time)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_user_sessions_status_started "
            "ON user_sessions (status, started_at)"
        )

        conn.execute("""
        CREATE TABLE IF NOT EXISTS category_rules (
            kind TEXT NOT NULL CHECK (kind IN ('app', 'site')),
            pattern TEXT NOT NULL,
            state TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (kind, pattern)
        )
        """)
        conn.execute("""
        CREATE TABLE IF NOT EXISTS devices (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            token_hash TEXT NOT NULL,
            paired_at TEXT NOT NULL,
            last_seen_at TEXT
        )
        """)
        # Phone times are UTC epoch milliseconds so they never depend on the
        # timezone of either device.
        conn.execute("""
        CREATE TABLE IF NOT EXISTS mobile_usage (
            device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
            record_id TEXT NOT NULL,
            package TEXT NOT NULL,
            app_label TEXT NOT NULL,
            started_at_ms INTEGER NOT NULL,
            duration_seconds INTEGER NOT NULL,
            PRIMARY KEY (device_id, record_id)
        )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_mobile_usage_started "
            "ON mobile_usage (started_at_ms)"
        )
        conn.execute("""
        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """)

        current_version = conn.execute("PRAGMA user_version").fetchone()[0]
        if current_version < SCHEMA_VERSION:
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

        conn.commit()
    finally:
        conn.close()
    load_category_rules()


def get_app_setting(key, default=None):
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT value FROM app_settings WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default
    finally:
        conn.close()


def set_app_setting(key, value):
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO app_settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )
        conn.commit()
    finally:
        conn.close()


def get_category_rules():
    conn = get_connection()
    try:
        return [dict(row) for row in conn.execute(
            "SELECT kind, pattern, state FROM category_rules "
            "ORDER BY kind, pattern"
        ).fetchall()]
    finally:
        conn.close()


def load_category_rules():
    set_custom_rules(get_category_rules())


def save_category_rule(kind, pattern, state):
    """Save, or with state None remove, one user-defined category rule."""
    pattern = pattern.strip().lower() if isinstance(pattern, str) else ""
    if kind not in {"app", "site"} or not pattern or len(pattern) > 80:
        raise ValueError("Choose a valid app or site.")
    if state is not None and state not in STATES:
        raise ValueError("Choose focused, neutral, or distracted.")
    conn = get_connection()
    try:
        if state is None:
            conn.execute(
                "DELETE FROM category_rules WHERE kind = ? AND pattern = ?",
                (kind, pattern),
            )
        else:
            conn.execute(
                "INSERT INTO category_rules (kind, pattern, state, updated_at) "
                "VALUES (?, ?, ?, ?) ON CONFLICT(kind, pattern) DO UPDATE SET "
                "state = excluded.state, updated_at = excluded.updated_at",
                (kind, pattern, state, datetime.now().isoformat(timespec="seconds")),
            )
        conn.commit()
    finally:
        conn.close()
    load_category_rules()


def get_privacy_preferences():
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT monitoring_enabled, activity_retention_days, default_focus_duration_minutes "
            "FROM privacy_preferences WHERE id = 1"
        ).fetchone()
        if not row:
            return {
                "monitoring_enabled": False,
                "activity_retention_days": DEFAULT_ACTIVITY_RETENTION_DAYS,
                "default_focus_duration_minutes": DEFAULT_FOCUS_DURATION_MINUTES,
            }
        return {
            "monitoring_enabled": bool(row["monitoring_enabled"]),
            "activity_retention_days": int(row["activity_retention_days"]),
            "default_focus_duration_minutes": int(row["default_focus_duration_minutes"]),
        }
    finally:
        conn.close()


def update_privacy_preferences(
    monitoring_enabled=None,
    activity_retention_days=None,
    default_focus_duration_minutes=None,
):
    assignments = []
    values = []
    if monitoring_enabled is not None:
        assignments.append("monitoring_enabled = ?")
        values.append(int(bool(monitoring_enabled)))
    if activity_retention_days is not None:
        if activity_retention_days not in ACTIVITY_RETENTION_OPTIONS:
            raise ValueError("Choose a supported activity retention period.")
        assignments.append("activity_retention_days = ?")
        values.append(activity_retention_days)
    if default_focus_duration_minutes is not None:
        if default_focus_duration_minutes not in FOCUS_DURATION_OPTIONS:
            raise ValueError("Choose a supported focus session duration.")
        assignments.append("default_focus_duration_minutes = ?")
        values.append(default_focus_duration_minutes)
    if not assignments:
        return get_privacy_preferences()

    conn = get_connection()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO privacy_preferences (id) VALUES (1)"
        )
        conn.execute(
            f"UPDATE privacy_preferences SET {', '.join(assignments)} WHERE id = 1",
            values,
        )
        conn.commit()
    finally:
        conn.close()
    return get_privacy_preferences()


def cleanup_expired_activity(retention_days, now=None):
    """Delete only closed automatic activity older than the chosen period."""
    if retention_days not in ACTIVITY_RETENTION_OPTIONS:
        raise ValueError("Choose a supported activity retention period.")
    from datetime import timedelta

    now = now or datetime.now()
    cutoff = (now - timedelta(days=retention_days)).isoformat(timespec="seconds")
    conn = get_connection()
    try:
        cursor = conn.execute(
            "DELETE FROM activity_log WHERE end_time IS NOT NULL "
            "AND julianday(end_time) < julianday(?)",
            (cutoff,),
        )
        conn.execute(
            "DELETE FROM mobile_usage WHERE started_at_ms < ?",
            (int((now - timedelta(days=retention_days)).timestamp() * 1000),),
        )
        conn.commit()
        return cursor.rowcount
    finally:
        conn.close()


def delete_activity_history():
    """Delete automatic activity only; user-controlled sessions are separate."""
    conn = get_connection()
    try:
        cursor = conn.execute("DELETE FROM activity_log")
        conn.execute("DELETE FROM mobile_usage")
        conn.commit()
        return cursor.rowcount
    finally:
        conn.close()


def close_open_activity(now=None):
    """Close the currently open automatic record so paused time is excluded."""
    now = now or datetime.now()
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id, start_time FROM activity_log WHERE end_time IS NULL "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not row:
            return False
        try:
            started = datetime.fromisoformat(row["start_time"])
            elapsed = (now - started).total_seconds()
            if elapsed < 0:
                return False
            duration = int(elapsed)
        except (TypeError, ValueError, OverflowError):
            # Do not turn a failed measurement into a zero-duration record
            # ending at the current time. Leave it open for safe recovery.
            return False
        cursor = conn.execute(
            "UPDATE activity_log SET end_time = ?, duration_seconds = ? "
            "WHERE id = ? AND end_time IS NULL",
            (now.isoformat(timespec="seconds"), duration, row["id"]),
        )
        conn.commit()
        return cursor.rowcount == 1
    finally:
        conn.close()


def close_open_activity_for_idle(idle_seconds, now=None):
    """End the open record when the user stopped, not when idle was noticed."""
    now = now or datetime.now()
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT id, start_time FROM activity_log WHERE end_time IS NULL "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not row:
            return False
        started = datetime.fromisoformat(row["start_time"])
        ended = max(started, now - timedelta(seconds=max(0, idle_seconds)))
        conn.execute(
            "UPDATE activity_log SET end_time = ?, duration_seconds = ? WHERE id = ?",
            (
                ended.isoformat(timespec="seconds"),
                int((ended - started).total_seconds()),
                row["id"],
            ),
        )
        conn.commit()
        return True
    finally:
        conn.close()


def close_open_activity_at_last_observation(now=None):
    """Close orphaned intervals at their last persisted collector observation.

    An open record left by a crashed backend has a duration that was last
    updated by the collector. Its end is therefore start_time plus that
    stored duration, not the time a later backend starts or a lookup fails.
    Invalid rows are left untouched and raise a generic error so collection
    cannot silently count an unobserved gap.
    """
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, start_time, duration_seconds FROM activity_log "
            "WHERE end_time IS NULL ORDER BY id ASC"
        ).fetchall()
        if not rows:
            return False

        close_times = []
        for row in rows:
            try:
                started = datetime.fromisoformat(row["start_time"])
                raw_duration = row["duration_seconds"]
                if raw_duration is None or isinstance(raw_duration, bool):
                    raise ValueError
                duration = int(raw_duration)
                if float(raw_duration) != duration or duration < 0:
                    raise ValueError

                observed_end = started + timedelta(seconds=duration)
                reference_now = now
                if reference_now is None:
                    reference_now = datetime.now(tz=started.tzinfo)
                elif started.tzinfo is not None and reference_now.tzinfo is None:
                    reference_now = reference_now.astimezone(started.tzinfo)
                elif started.tzinfo is None and reference_now.tzinfo is not None:
                    reference_now = reference_now.astimezone().replace(tzinfo=None)
                elif started.tzinfo is not None:
                    reference_now = reference_now.astimezone(started.tzinfo)

                if observed_end > reference_now:
                    raise ValueError
            except (TypeError, ValueError, OverflowError):
                raise RuntimeError(
                    "An open activity record could not be safely finalized."
                ) from None
            close_times.append((observed_end.isoformat(timespec="seconds"), row["id"]))

        for observed_end, record_id in close_times:
            conn.execute(
                "UPDATE activity_log SET end_time = ? WHERE id = ? AND end_time IS NULL",
                (observed_end, record_id),
            )
        conn.commit()
        return True
    finally:
        conn.close()


# ============================================================
# LOG ACTIVITY
# ============================================================

def log_activity(process, window_title):

    conn = get_connection()

    now = datetime.now()


    # --------------------------------------------------------
    # Find only the currently open activity record
    # --------------------------------------------------------

    last = conn.execute("""
        SELECT *
        FROM activity_log
        WHERE end_time IS NULL
        ORDER BY id DESC
        LIMIT 1
    """).fetchone()


    # --------------------------------------------------------
    # Existing activity
    # --------------------------------------------------------

    if last:

        last_start = datetime.fromisoformat(
            last["start_time"]
        )

        last_observed = last_start + timedelta(
            seconds=max(0, int(last["duration_seconds"] or 0))
        )
        gap = (now - last_observed).total_seconds()
        if gap > MAX_OBSERVATION_GAP_SECONDS:
            conn.execute(
                "UPDATE activity_log SET end_time = ? WHERE id = ?",
                (last_observed.isoformat(timespec="seconds"), last["id"]),
            )
            last = None

    if last:

        # ----------------------------------------------------
        # Same activity
        # ----------------------------------------------------

        if (
            last["process"] == process
            and
            last["window_title"] == window_title
        ):

            duration = int(
                (now - last_start).total_seconds()
            )

            conn.execute("""
                UPDATE activity_log

                SET duration_seconds = ?

                WHERE id = ?
            """, (
                max(duration, 0),
                last["id"]
            ))


        # ----------------------------------------------------
        # Activity changed
        # ----------------------------------------------------

        else:

            previous_duration = int(
                (now - last_start).total_seconds()
            )

            previous_duration = max(
                previous_duration,
                0
            )


            # Close previous activity
            conn.execute("""
                UPDATE activity_log

                SET end_time = ?,
                    duration_seconds = ?

                WHERE id = ?
            """, (
                now.isoformat(
                    timespec="seconds"
                ),

                previous_duration,

                last["id"]
            ))


            # Start new activity
            conn.execute("""
                INSERT INTO activity_log
                (
                    process,
                    window_title,
                    start_time,
                    end_time,
                    duration_seconds
                )

                VALUES (?, ?, ?, NULL, 0)
            """, (
                process,
                window_title,
                now.isoformat(
                    timespec="seconds"
                )
            ))


    # --------------------------------------------------------
    # No existing activity
    # --------------------------------------------------------

    else:

        conn.execute("""
            INSERT INTO activity_log
            (
                process,
                window_title,
                start_time,
                end_time,
                duration_seconds
            )

            VALUES (?, ?, ?, NULL, 0)
        """, (
            process,
            window_title,
            now.isoformat(
                timespec="seconds"
            )
        ))


    conn.commit()

    conn.close()


# ============================================================
# RECENT ACTIVITY
# ============================================================

def get_recent_activity(limit=20):

    conn = get_connection()

    rows = conn.execute("""
        SELECT *

        FROM activity_log

        ORDER BY id DESC

        LIMIT ?
    """, (
        limit,
    )).fetchall()

    conn.close()

    return [
        dict(row)
        for row in rows
    ]


# ============================================================
# CURRENT SESSION
# ============================================================

def get_current_session():

    conn = get_connection()

    row = conn.execute("""
        SELECT *

        FROM activity_log

        WHERE end_time IS NULL

        ORDER BY id DESC

        LIMIT 1
    """).fetchone()

    conn.close()


    if not row:

        return None


    session = dict(row)


    try:

        start_time = datetime.fromisoformat(
            session["start_time"]
        )

        now = datetime.now()

        live_duration = int(
            (
                now - start_time
            ).total_seconds()
        )

        session["duration_seconds"] = max(
            live_duration,
            0
        )


    except Exception:

        session["duration_seconds"] = (
            session.get(
                "duration_seconds"
            )
            or 0
        )


    return session


# ============================================================
# HISTORICAL ACTIVITY CLASSIFICATION
# ============================================================

def classify_logged_activity(
    process,
    window_title
):

    # IMPORTANT:
    #
    # Use the SAME classification engine
    # as the live monitoring system.
    #
    # This prevents:
    #
    # live system → distracted
    #
    # historical system → neutral
    #
    # from happening.

    return classify_activity(
        process,
        window_title
    )


# ============================================================
# TODAY'S STATISTICS
# ============================================================

def get_today_stats(include_current_open=False):

    conn = get_connection()

    rows = conn.execute("""
        SELECT *

        FROM activity_log

        WHERE DATE(start_time)
            = DATE('now', 'localtime')

        ORDER BY id ASC
    """).fetchall()

    conn.close()


    total_focus_seconds = 0

    total_distraction_seconds = 0

    distraction_count = 0
    observed_record_count = 0


    for row in rows:

        state = classify_logged_activity(
            row["process"],
            row["window_title"]
        )


        duration = (
            row["duration_seconds"]
            or 0
        )


        # ----------------------------------------------------
        # Current open activity
        # ----------------------------------------------------

        if row["end_time"] is None:

            # A leftover open row is not proof that it is still being
            # observed. Callers may include it only with a fresh collector
            # snapshot from the existing monitoring freshness check.
            if not include_current_open:
                continue

            try:

                start_time = datetime.fromisoformat(
                    row["start_time"]
                )

                duration = int(
                    (
                        datetime.now()
                        - start_time
                    ).total_seconds()
                )

                duration = max(
                    duration,
                    0
                )


            except Exception:

                duration = 0


        # A current row is live and may legitimately exceed the historical
        # per-record stale limit; closed history uses the established limit.
        if row["end_time"] is not None:
            duration = get_valid_duration({"duration_seconds": duration})
        else:
            try:
                duration = max(0, int(duration or 0))
            except (TypeError, ValueError, OverflowError):
                duration = 0
        if duration <= 0 or state not in {"focused", "distracted", "neutral"}:
            continue

        observed_record_count += 1

        # ----------------------------------------------------
        # Focused
        # ----------------------------------------------------

        if state == "focused":

            total_focus_seconds += duration


        # ----------------------------------------------------
        # Distracted
        # ----------------------------------------------------

        elif state == "distracted":

            total_distraction_seconds += duration

            distraction_count += 1


    return {

        "focus_seconds":
            total_focus_seconds,

        "distraction_seconds":
            total_distraction_seconds,

        "distraction_count":
            distraction_count,

        "available": observed_record_count > 0,

        "observed_record_count": observed_record_count,

        "classified_activity_seconds": (
            total_focus_seconds + total_distraction_seconds
        ),

        "focus_share_available": (
            total_focus_seconds + total_distraction_seconds
        ) > 0,

        "availability_message": (
            None if observed_record_count > 0 else
            "No valid activity observations are available for today."
        ),

    }


# ============================================================
# SESSION STATISTICS
# ============================================================

_session_stats_lock = threading.Lock()
_session_stats_cache = (None, None)


def get_session_stats():
    """Return session statistics, rebuilt only when stored activity changes."""
    global _session_stats_cache
    conn = get_connection()
    try:
        fingerprint = tuple(conn.execute(
            "SELECT COUNT(*), MAX(id), COUNT(end_time), MAX(end_time), "
            "SUM(CASE WHEN end_time IS NOT NULL THEN duration_seconds END), "
            "MAX(CASE WHEN end_time IS NULL THEN duration_seconds / 15 END) "
            "FROM activity_log"
        ).fetchone())
    finally:
        conn.close()
    key = (str(resolve_database_path()), custom_rules_version(), fingerprint)
    with _session_stats_lock:
        if _session_stats_cache[0] == key:
            return copy.deepcopy(_session_stats_cache[1])
    result = _build_session_stats()
    with _session_stats_lock:
        _session_stats_cache = (key, copy.deepcopy(result))
    return result


def _build_session_stats():

    activities = get_activity_history()


    if not activities:

        return {

            "focus_session_count":
                0,

            "distraction_session_count":
                0,

            "neutral_session_count":
                0,

            "longest_focus_session":
                None,

            "longest_distraction_session":
                None,

            "recent_sessions":
                []

        }


    # --------------------------------------------------------
    # Build behavioral sessions
    # --------------------------------------------------------

    sessions = build_sessions(
        activities
    )


    formatted_sessions = []


    for index, session in enumerate(
        sessions,
        start=1
    ):

        formatted_sessions.append({

            "id":
                index,

            "state":
                session["state"],

            "start_time":
                session["start_time"],

            "end_time":
                session["end_time"],

            "duration_seconds":
                session["duration_seconds"],

            "records":
                session["records"],

            "apps":
                list(
                    session["apps"]
                )

        })


    # ========================================================
    # GROUP BY STATE
    # ========================================================

    focus_sessions = [

        session

        for session in formatted_sessions

        if session["state"] == "focused"

    ]


    distraction_sessions = [

        session

        for session in formatted_sessions

        if session["state"] == "distracted"

    ]


    neutral_sessions = [

        session

        for session in formatted_sessions

        if session["state"] == "neutral"

    ]


    # ========================================================
    # LONGEST SESSIONS
    # ========================================================

    longest_focus = max(

        focus_sessions,

        key=lambda session:
            session["duration_seconds"],

        default=None

    )


    longest_distraction = max(

        distraction_sessions,

        key=lambda session:
            session["duration_seconds"],

        default=None

    )


    # ========================================================
    # RETURN
    # ========================================================

    return {

        "focus_session_count":
            len(focus_sessions),

        "distraction_session_count":
            len(distraction_sessions),

        "neutral_session_count":
            len(neutral_sessions),

        "longest_focus_session":
            longest_focus,

        "longest_distraction_session":
            longest_distraction,

        "recent_sessions":
            formatted_sessions[-10:]

    }


# ============================================================
# USER-CONTROLLED FOCUS AND BREAK SESSIONS
# ============================================================

def finish_expired_user_session(conn=None):

    owns_connection = conn is None

    if owns_connection:
        conn = get_connection()

    now = datetime.now().isoformat(timespec="seconds")

    conn.execute("""
        UPDATE user_sessions
        SET status = 'completed',
            finished_at = ends_at,
            actual_duration_seconds = COALESCE(
                planned_duration_seconds,
                duration_seconds,
                0
            )
        WHERE status = 'active'
          AND ends_at <= ?
    """, (now,))

    if owns_connection:
        conn.commit()
        conn.close()


def get_active_user_session():

    conn = get_connection()
    finish_expired_user_session(conn)

    row = conn.execute("""
        SELECT *
        FROM user_sessions
        WHERE status = 'active'
        ORDER BY id DESC
        LIMIT 1
    """).fetchone()

    conn.commit()
    conn.close()

    return dict(row) if row else None


def get_recent_user_focus_sessions(limit=10):

    conn = get_connection()
    finish_expired_user_session(conn)

    rows = conn.execute("""
        SELECT *
        FROM user_sessions
        WHERE session_type = 'focus'
          AND status IN ('completed', 'ended_early')
        ORDER BY id DESC
        LIMIT ?
    """, (limit,)).fetchall()

    conn.commit()
    conn.close()

    return [dict(row) for row in rows]


def get_user_focus_summary():

    conn = get_connection()
    finish_expired_user_session(conn)

    row = conn.execute("""
        SELECT
            SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END)
                AS completed_count,
            SUM(CASE WHEN status = 'ended_early' THEN 1 ELSE 0 END)
                AS ended_early_count,
            COALESCE(SUM(CASE
                WHEN status = 'completed'
                    THEN actual_duration_seconds
                ELSE 0
            END), 0) AS total_completed_focus_seconds,
            AVG(CASE
                WHEN status = 'completed'
                    THEN actual_duration_seconds
                ELSE NULL
            END) AS average_completed_focus_seconds
        FROM user_sessions
        WHERE session_type = 'focus'
    """).fetchone()

    conn.commit()
    conn.close()

    summary = dict(row)
    summary["completed_count"] = summary["completed_count"] or 0
    summary["ended_early_count"] = summary["ended_early_count"] or 0
    summary["total_completed_focus_seconds"] = int(
        summary["total_completed_focus_seconds"] or 0
    )
    summary["average_completed_focus_seconds"] = round(
        summary["average_completed_focus_seconds"] or 0
    )

    return summary


def get_user_focus_sessions_for_analytics():
    """Return only timestamps/status needed to align activity with focus timers."""
    conn = get_connection()
    finish_expired_user_session(conn)
    rows = conn.execute("""
        SELECT started_at, finished_at, status
        FROM user_sessions
        WHERE session_type = 'focus'
        ORDER BY started_at ASC, id ASC
    """).fetchall()
    conn.commit()
    conn.close()
    return [dict(row) for row in rows]


def start_user_session(session_type, duration_seconds):

    conn = get_connection()
    finish_expired_user_session(conn)

    active = conn.execute("""
        SELECT id
        FROM user_sessions
        WHERE status = 'active'
        LIMIT 1
    """).fetchone()

    if active:
        conn.commit()
        conn.close()
        return None

    started_at = datetime.now()
    ends_at = datetime.fromtimestamp(
        started_at.timestamp() + duration_seconds
    )

    cursor = conn.execute("""
        INSERT INTO user_sessions
        (
            session_type,
            duration_seconds,
            started_at,
            ends_at,
            status,
            planned_duration_seconds
        )
        VALUES (?, ?, ?, ?, 'active', ?)
    """, (
        session_type,
        duration_seconds,
        started_at.isoformat(timespec="seconds"),
        ends_at.isoformat(timespec="seconds"),
        duration_seconds
    ))

    row = conn.execute("""
        SELECT * FROM user_sessions WHERE id = ?
    """, (cursor.lastrowid,)).fetchone()

    conn.commit()
    conn.close()

    return dict(row)


def end_user_session():

    conn = get_connection()
    finish_expired_user_session(conn)

    row = conn.execute("""
        SELECT *
        FROM user_sessions
        WHERE status = 'active'
        ORDER BY id DESC
        LIMIT 1
    """).fetchone()

    if not row:
        conn.commit()
        conn.close()
        return None

    finished_at_datetime = datetime.now()
    finished_at = finished_at_datetime.isoformat(timespec="seconds")
    started_at = datetime.fromisoformat(row["started_at"])
    planned_duration = (
        row["planned_duration_seconds"]
        or row["duration_seconds"]
    )
    actual_duration = min(
        planned_duration,
        max(0, int((finished_at_datetime - started_at).total_seconds()))
    )

    conn.execute("""
        UPDATE user_sessions
        SET status = 'ended_early',
            finished_at = ?,
            actual_duration_seconds = ?
        WHERE id = ?
    """, (finished_at, actual_duration, row["id"]))

    updated = conn.execute("""
        SELECT * FROM user_sessions WHERE id = ?
    """, (row["id"],)).fetchone()

    conn.commit()
    conn.close()

    return dict(updated)


def save_user_session_deep_focus_metrics(session_id, metrics):
    """Persist one finalized session's observed metrics, without overwriting it."""
    if not isinstance(metrics, dict):
        return False

    try:
        observed_seconds = max(0, int(metrics.get("observed_seconds") or 0))
        coverage = float(metrics.get("observation_coverage"))
    except (TypeError, ValueError, OverflowError):
        observed_seconds = 0
        coverage = 0.0

    available = bool(
        metrics.get("measurements_available")
        and observed_seconds > 0
        and 0 < coverage <= 1
    )

    def optional_count(key):
        try:
            value = int(metrics[key])
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
        return max(0, value)

    values = {
        "deep_focus_metrics_available": int(available),
        "deep_focus_observed_seconds": observed_seconds if available else None,
        "deep_focus_observation_coverage": coverage if available else None,
        "deep_focus_metrics_complete": (
            int(bool(metrics.get("metrics_complete"))) if available else None
        ),
        "deep_focus_focused_seconds": (
            optional_count("focused_seconds") if available else None
        ),
        "deep_focus_distracted_seconds": (
            optional_count("distracted_seconds") if available else None
        ),
        "deep_focus_distraction_count": (
            optional_count("distraction_count") if available else None
        ),
        "deep_focus_interruptions": (
            optional_count("interruptions") if available else None
        ),
        "deep_focus_switch_count": (
            optional_count("switch_count") if available else None
        ),
        "deep_focus_switch_count_complete": (
            int(bool(metrics.get("switch_count_complete"))) if available else None
        ),
    }
    assignments = ", ".join(f"{column} = ?" for column in values)
    conn = get_connection()
    try:
        cursor = conn.execute(
            f"UPDATE user_sessions SET {assignments} "
            "WHERE id = ? AND session_type = 'focus' "
            "AND status IN ('completed', 'ended_early') "
            "AND deep_focus_metrics_available IS NULL",
            (*values.values(), session_id),
        )
        conn.commit()
        return cursor.rowcount == 1
    finally:
        conn.close()
