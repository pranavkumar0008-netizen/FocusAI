//! SQLite storage. The schema matches earlier FocusAI versions, so existing
//! history opens unchanged.

use std::path::{Path, PathBuf};
use std::sync::{Mutex, MutexGuard};

use chrono::{Duration, NaiveDateTime};
use rusqlite::{Connection, OptionalExtension, Row, params};
use serde::{Deserialize, Serialize};
use ts_rs::TS;

use crate::classify::{RuleKind, State};
use crate::history::{Span, Split};
use crate::time;

pub type Result<T> = rusqlite::Result<T>;

pub const RETENTION_DAYS: [i64; 4] = [30, 90, 180, 365];
pub const FOCUS_MINUTES: [i64; 3] = [25, 45, 60];
/// The collector writes every second. A larger gap means the PC slept, so that
/// time must not be counted as activity.
const MAX_OBSERVATION_GAP_SECONDS: i64 = 30;
/// Rejects corrupted rows; real records are closed when the user goes away.
pub const MAX_RECORD_SECONDS: i64 = 4 * 60 * 60;

const SCHEMA: &str = "
CREATE TABLE IF NOT EXISTS activity_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, process TEXT NOT NULL, window_title TEXT,
    start_time TEXT NOT NULL, end_time TEXT, duration_seconds INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS user_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_type TEXT NOT NULL,
    duration_seconds INTEGER NOT NULL, started_at TEXT NOT NULL, ends_at TEXT NOT NULL,
    finished_at TEXT, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS privacy_preferences (
    id INTEGER PRIMARY KEY CHECK (id = 1), monitoring_enabled INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS category_rules (
    kind TEXT NOT NULL CHECK (kind IN ('app', 'site')), pattern TEXT NOT NULL,
    state TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY (kind, pattern));
CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, token_hash TEXT NOT NULL,
    paired_at TEXT NOT NULL, last_seen_at TEXT);
CREATE TABLE IF NOT EXISTS mobile_usage (
    device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE, record_id TEXT NOT NULL,
    package TEXT NOT NULL, app_label TEXT NOT NULL, started_at_ms INTEGER NOT NULL,
    duration_seconds INTEGER NOT NULL, PRIMARY KEY (device_id, record_id));
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER NOT NULL, start_time TEXT NOT NULL,
    end_time TEXT NOT NULL, state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_activity_log_start_time ON activity_log (start_time);
CREATE INDEX IF NOT EXISTS idx_activity_log_end_time ON activity_log (end_time);
CREATE INDEX IF NOT EXISTS idx_user_sessions_status_started ON user_sessions (status, started_at);
CREATE INDEX IF NOT EXISTS idx_conversations_start ON conversations (start_time);
CREATE INDEX IF NOT EXISTS idx_mobile_usage_started ON mobile_usage (started_at_ms);
";

/// Columns added after the first release, created when missing.
const LATER_COLUMNS: &[(&str, &str, &str)] = &[
    ("privacy_preferences", "activity_retention_days", "INTEGER NOT NULL DEFAULT 90"),
    ("privacy_preferences", "default_focus_duration_minutes", "INTEGER NOT NULL DEFAULT 25"),
    ("user_sessions", "planned_duration_seconds", "INTEGER"),
    ("user_sessions", "actual_duration_seconds", "INTEGER"),
    ("user_sessions", "deep_focus_metrics_available", "INTEGER"),
    ("user_sessions", "deep_focus_observed_seconds", "INTEGER"),
    ("user_sessions", "deep_focus_observation_coverage", "REAL"),
    ("user_sessions", "deep_focus_metrics_complete", "INTEGER"),
    ("user_sessions", "deep_focus_focused_seconds", "INTEGER"),
    ("user_sessions", "deep_focus_distracted_seconds", "INTEGER"),
    ("user_sessions", "deep_focus_distraction_count", "INTEGER"),
    ("user_sessions", "deep_focus_interruptions", "INTEGER"),
    ("user_sessions", "deep_focus_switch_count", "INTEGER"),
    ("user_sessions", "deep_focus_switch_count_complete", "INTEGER"),
    ("user_sessions", "mode", "TEXT NOT NULL DEFAULT 'apps'"),
    ("mobile_usage", "state", "TEXT"),
    ("devices", "usage_allowed", "INTEGER"),
];

/// One stretch of time in one window.
#[derive(Clone, Debug)]
pub struct Activity {
    pub process: String,
    pub title: String,
    pub start: NaiveDateTime,
    pub seconds: i64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, TS)]
#[serde(rename_all = "lowercase")]
#[ts(export)]
pub enum SessionKind {
    Focus,
    Break,
}

/// What a focus session is judged by.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize, TS)]
#[serde(rename_all = "lowercase")]
#[ts(export)]
pub enum Mode {
    #[default]
    Apps,
    Both,
    Voice,
}

impl Mode {
    pub fn listens(self) -> bool {
        self != Mode::Apps
    }

    fn as_str(self) -> &'static str {
        match self {
            Mode::Apps => "apps",
            Mode::Both => "both",
            Mode::Voice => "voice",
        }
    }

    fn parse(value: &str) -> Mode {
        [Mode::Both, Mode::Voice].into_iter().find(|mode| mode.as_str() == value).unwrap_or_default()
    }
}

/// A focus or break timer the user started.
#[derive(Clone, Debug, PartialEq, Serialize, TS)]
#[ts(export)]
pub struct Session {
    #[ts(type = "number")]
    pub id: i64,
    pub kind: SessionKind,
    pub mode: Mode,
    pub started_at: NaiveDateTime,
    pub ends_at: NaiveDateTime,
    #[ts(type = "number")]
    pub planned_seconds: i64,
    #[ts(type = "number")]
    pub actual_seconds: i64,
    pub completed: bool,
    /// How much of the session was observed, from 0 to 1.
    pub coverage: Option<f64>,
    #[ts(type = "number | null")]
    pub distractions: Option<i64>,
    #[ts(type = "number | null")]
    pub switches: Option<i64>,
    /// The focus score, from 0 to 100.
    #[ts(type = "number | null")]
    pub score: Option<i64>,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, TS)]
#[ts(export)]
pub struct SessionTotals {
    #[ts(type = "number")]
    pub completed: i64,
    #[ts(type = "number")]
    pub ended_early: i64,
    #[ts(type = "number")]
    pub total_seconds: i64,
    #[ts(type = "number")]
    pub average_seconds: i64,
}

/// What was measured while a focus session ran.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Measured {
    pub observed: i64,
    pub focused: i64,
    pub distracted: i64,
    pub distractions: i64,
    pub interruptions: i64,
    pub switches: i64,
    pub coverage: f64,
    pub complete: bool,
}

impl Measured {
    pub fn split(&self) -> Split {
        let neutral = (self.observed - self.focused - self.distracted).max(0);
        Split { focused: self.focused, neutral, distracted: self.distracted }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, TS)]
#[ts(export)]
pub struct Preferences {
    pub monitoring: bool,
    #[ts(type = "number")]
    pub retention_days: i64,
    #[ts(type = "number")]
    pub focus_minutes: i64,
}

#[derive(Clone, Debug, Serialize, TS)]
#[ts(export)]
pub struct Rule {
    pub kind: RuleKind,
    pub pattern: String,
    /// What a phone app is called; its pattern is a name like `com.slack`.
    pub name: Option<String>,
    pub state: State,
}

#[derive(Clone, Debug, Serialize, TS)]
#[ts(export)]
pub struct Device {
    pub id: String,
    pub name: String,
    pub last_seen_at: Option<String>,
    /// Whether the phone lets FocusAI see app usage. Unknown until it says so.
    pub usage_allowed: Option<bool>,
}

#[derive(Clone, Debug)]
pub struct PhoneUse {
    pub package: String,
    pub label: String,
    pub started_ms: i64,
    pub seconds: i64,
    /// What the phone counts this app as, before the user's own rules.
    pub state: Option<State>,
}

pub fn data_directory() -> PathBuf {
    std::env::var_os("FOCUSAI_DATA")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(std::env::var_os("LOCALAPPDATA").unwrap_or_default()).join("FocusAI"))
}

pub struct Db(Mutex<Connection>);

fn session_from(row: &Row) -> Result<Session> {
    let when = |name| -> Result<NaiveDateTime> { Ok(time::parse(&row.get::<_, String>(name)?).unwrap_or_default()) };
    let measured = row.get::<_, Option<i64>>("deep_focus_metrics_available")? == Some(1);
    let seconds = |name| -> Result<i64> { Ok(row.get::<_, Option<i64>>(name)?.unwrap_or(0)) };
    let (focused, distracted) = (seconds("deep_focus_focused_seconds")?, seconds("deep_focus_distracted_seconds")?);
    let neutral = (seconds("deep_focus_observed_seconds")? - focused - distracted).max(0);
    Ok(Session {
        id: row.get("id")?,
        mode: Mode::parse(&row.get::<_, String>("mode")?),
        score: if measured { Split { focused, neutral, distracted }.score() } else { None },
        kind: if row.get::<_, String>("session_type")? == "focus" { SessionKind::Focus } else { SessionKind::Break },
        started_at: when("started_at")?,
        ends_at: when("ends_at")?,
        planned_seconds: row
            .get::<_, Option<i64>>("planned_duration_seconds")?
            .map_or_else(|| row.get("duration_seconds"), Ok)?,
        actual_seconds: row.get::<_, Option<i64>>("actual_duration_seconds")?.unwrap_or(0),
        completed: row.get::<_, String>("status")? == "completed",
        coverage: if measured { row.get("deep_focus_observation_coverage")? } else { None },
        distractions: if measured { row.get("deep_focus_distraction_count")? } else { None },
        switches: if measured { row.get("deep_focus_switch_count")? } else { None },
    })
}

impl Db {
    pub fn open(path: &Path) -> Result<Db> {
        if let Some(parent) = path.parent() {
            let _ = std::fs::create_dir_all(parent);
        }
        Db::prepare(Connection::open(path)?)
    }

    fn prepare(conn: Connection) -> Result<Db> {
        conn.busy_timeout(std::time::Duration::from_secs(5))?;
        // Some drives do not support WAL; the default mode still works there.
        let _ = conn.pragma_update(None, "journal_mode", "WAL");
        conn.pragma_update(None, "synchronous", "NORMAL")?;
        conn.pragma_update(None, "foreign_keys", "ON")?;
        conn.execute_batch(SCHEMA)?;
        for (table, column, kind) in LATER_COLUMNS {
            let exists: bool = conn.query_row(
                "SELECT EXISTS (SELECT 1 FROM pragma_table_info(?1) WHERE name = ?2)",
                [table, column],
                |row| row.get(0),
            )?;
            if !exists {
                conn.execute_batch(&format!("ALTER TABLE {table} ADD COLUMN {column} {kind}"))?;
            }
        }
        conn.execute_batch(
            "INSERT OR IGNORE INTO privacy_preferences (id) VALUES (1);
             UPDATE user_sessions SET planned_duration_seconds = duration_seconds
                 WHERE planned_duration_seconds IS NULL;
             UPDATE user_sessions SET actual_duration_seconds = CASE
                 WHEN status = 'completed' THEN planned_duration_seconds
                 WHEN finished_at IS NOT NULL THEN MAX(0, CAST(
                     (julianday(finished_at) - julianday(started_at)) * 86400 AS INTEGER)) END
                 WHERE actual_duration_seconds IS NULL AND status != 'active';
             PRAGMA user_version = 2;",
        )?;
        Ok(Db(Mutex::new(conn)))
    }

    fn conn(&self) -> MutexGuard<'_, Connection> {
        self.0.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    // Activity

    /// Extend the open record, or close it and begin another.
    pub fn log_activity(&self, process: &str, title: &str, now: NaiveDateTime) -> Result<()> {
        let mut conn = self.conn();
        let tx = conn.transaction()?;
        let open = tx
            .query_row(
                "SELECT id, process, window_title, start_time, duration_seconds FROM activity_log
                 WHERE end_time IS NULL ORDER BY id DESC LIMIT 1",
                [],
                |row| {
                    Ok((
                        row.get::<_, i64>(0)?,
                        row.get::<_, String>(1)?,
                        row.get::<_, Option<String>>(2)?.unwrap_or_default(),
                        row.get::<_, String>(3)?,
                        row.get::<_, Option<i64>>(4)?.unwrap_or(0).max(0),
                    ))
                },
            )
            .optional()?;
        if let Some((id, open_process, open_title, start, duration)) = open {
            let started = time::parse(&start).unwrap_or(now);
            let observed = started + Duration::seconds(duration);
            let stale = (now - observed).num_seconds() > MAX_OBSERVATION_GAP_SECONDS;
            let same = open_process == process && open_title == title;
            let (end, seconds) = if stale { (observed, duration) } else { (now, time::seconds(started, now)) };
            if same && !stale {
                tx.execute("UPDATE activity_log SET duration_seconds = ?1 WHERE id = ?2", params![seconds, id])?;
                return tx.commit();
            }
            tx.execute(
                "UPDATE activity_log SET end_time = ?1, duration_seconds = ?2 WHERE id = ?3",
                params![time::text(end), seconds, id],
            )?;
        }
        tx.execute(
            "INSERT INTO activity_log (process, window_title, start_time, duration_seconds) VALUES (?1, ?2, ?3, 0)",
            params![process, title, time::text(now)],
        )?;
        tx.commit()
    }

    /// Close any open record at `end`, or where it was last seen if that is earlier.
    pub fn close_activity(&self, end: Option<NaiveDateTime>) -> Result<()> {
        let conn = self.conn();
        let open: Vec<(i64, String, i64)> = conn
            .prepare("SELECT id, start_time, COALESCE(duration_seconds, 0) FROM activity_log WHERE end_time IS NULL")?
            .query_map([], |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)))?
            .collect::<Result<_>>()?;
        for (id, start, duration) in open {
            let Some(started) = time::parse(&start) else { continue };
            let observed = started + Duration::seconds(duration.max(0));
            let end = end.map_or(observed, |end| end.min(observed)).max(started);
            conn.execute(
                "UPDATE activity_log SET end_time = ?1, duration_seconds = ?2 WHERE id = ?3",
                params![time::text(end), time::seconds(started, end), id],
            )?;
        }
        Ok(())
    }

    /// Valid records that were still going at or after `since`, oldest first.
    pub fn activity_since(&self, since: Option<NaiveDateTime>) -> Result<Vec<Activity>> {
        let since = since.map(time::text).unwrap_or_default();
        let conn = self.conn();
        let mut query = conn.prepare_cached(
            "SELECT process, COALESCE(window_title, ''), start_time, end_time, duration_seconds
             FROM activity_log WHERE (end_time IS NULL OR end_time >= ?1)
             AND duration_seconds BETWEEN 1 AND ?2 ORDER BY start_time, id",
        )?;
        let rows = query.query_map(params![since, MAX_RECORD_SECONDS], |row| {
            Ok((
                row.get::<_, String>(0)?,
                row.get::<_, String>(1)?,
                row.get::<_, String>(2)?,
                row.get::<_, Option<String>>(3)?,
                row.get::<_, i64>(4)?,
            ))
        })?;
        let mut result = Vec::new();
        for row in rows {
            let (process, title, start, end, seconds) = row?;
            let Some(start) = time::parse(&start) else { continue };
            let ends_well = end.is_none_or(|end| time::parse(&end).is_some_and(|end| end >= start));
            if ends_well {
                result.push(Activity { process, title, start, seconds });
            }
        }
        Ok(result)
    }

    pub fn delete_expired(&self, days: i64, now: NaiveDateTime) -> Result<usize> {
        let cutoff = now - Duration::days(days);
        let conn = self.conn();
        conn.execute("DELETE FROM mobile_usage WHERE started_at_ms < ?1", [time::epoch_ms(cutoff)])?;
        conn.execute("DELETE FROM conversations WHERE end_time < ?1", [time::text(cutoff)])?;
        conn.execute("DELETE FROM activity_log WHERE end_time IS NOT NULL AND end_time < ?1", [time::text(cutoff)])
    }

    pub fn delete_activity(&self) -> Result<usize> {
        let mut conn = self.conn();
        let tx = conn.transaction()?;
        tx.execute("DELETE FROM mobile_usage", [])?;
        tx.execute("DELETE FROM conversations", [])?;
        let count = tx.execute("DELETE FROM activity_log", [])?;
        tx.commit()?;
        Ok(count)
    }

    // Conversations. Only what they counted as is stored, never the words.

    pub fn save_talk(&self, session: i64, talk: &Span) -> Result<()> {
        self.conn().execute(
            "INSERT INTO conversations (session_id, start_time, end_time, state) VALUES (?1, ?2, ?3, ?4)",
            params![session, time::text(talk.start), time::text(talk.end), talk.state.as_str()],
        )?;
        Ok(())
    }

    /// Conversations that were still going at or after `since`, oldest first.
    pub fn talk_since(&self, since: NaiveDateTime) -> Result<Vec<Span>> {
        let rows: Vec<(String, String, String)> = self
            .conn()
            .prepare_cached(
                "SELECT start_time, end_time, state FROM conversations WHERE end_time >= ?1 ORDER BY start_time, id",
            )?
            .query_map([time::text(since)], |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)))?
            .collect::<Result<_>>()?;
        Ok(rows
            .iter()
            .filter_map(|(start, end, state)| {
                Some(Span { start: time::parse(start)?, end: time::parse(end)?, state: State::parse(state)? })
            })
            .collect())
    }

    // Settings and categories

    pub fn preferences(&self) -> Result<Preferences> {
        self.conn().query_row(
            "SELECT monitoring_enabled, activity_retention_days, default_focus_duration_minutes
             FROM privacy_preferences WHERE id = 1",
            [],
            |row| Ok(Preferences { monitoring: row.get(0)?, retention_days: row.get(1)?, focus_minutes: row.get(2)? }),
        )
    }

    pub fn save_preferences(&self, values: &Preferences) -> Result<()> {
        self.conn().execute(
            "UPDATE privacy_preferences SET monitoring_enabled = ?1, activity_retention_days = ?2,
             default_focus_duration_minutes = ?3 WHERE id = 1",
            params![values.monitoring, values.retention_days, values.focus_minutes],
        )?;
        Ok(())
    }

    pub fn setting(&self, key: &str) -> Result<Option<String>> {
        self.conn().query_row("SELECT value FROM app_settings WHERE key = ?1", [key], |row| row.get(0)).optional()
    }

    pub fn save_setting(&self, key: &str, value: &str) -> Result<()> {
        self.conn().execute(
            "INSERT INTO app_settings (key, value) VALUES (?1, ?2)
             ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            [key, value],
        )?;
        Ok(())
    }

    pub fn rules(&self) -> Result<Vec<Rule>> {
        self.conn()
            .prepare(
                "SELECT kind, pattern, state,
                 (SELECT app_label FROM mobile_usage WHERE kind = 'app' AND lower(package) = pattern LIMIT 1)
                 FROM category_rules ORDER BY kind, pattern",
            )?
            .query_map([], |row| {
                Ok(Rule {
                    kind: if row.get::<_, String>(0)? == "app" { RuleKind::App } else { RuleKind::Site },
                    pattern: row.get(1)?,
                    state: State::parse(&row.get::<_, String>(2)?).unwrap_or(State::Neutral),
                    name: row.get(3)?,
                })
            })?
            .collect()
    }

    pub fn save_rule(&self, kind: RuleKind, pattern: &str, state: Option<State>) -> Result<()> {
        let conn = self.conn();
        match state {
            None => {
                conn.execute("DELETE FROM category_rules WHERE kind = ?1 AND pattern = ?2", [kind.as_str(), pattern])?
            }
            Some(state) => conn.execute(
                "INSERT INTO category_rules (kind, pattern, state, updated_at) VALUES (?1, ?2, ?3, ?4)
                 ON CONFLICT(kind, pattern) DO UPDATE SET state = excluded.state, updated_at = excluded.updated_at",
                params![kind.as_str(), pattern, state.as_str(), time::text(time::now())],
            )?,
        };
        Ok(())
    }

    // Focus and break sessions

    /// Mark timers that ran out as completed.
    pub fn finish_expired_sessions(&self, now: NaiveDateTime) -> Result<()> {
        self.conn().execute(
            "UPDATE user_sessions SET status = 'completed', finished_at = ends_at,
             actual_duration_seconds = COALESCE(planned_duration_seconds, duration_seconds)
             WHERE status = 'active' AND ends_at <= ?1",
            [time::text(now)],
        )?;
        Ok(())
    }

    pub fn active_session(&self, now: NaiveDateTime) -> Result<Option<Session>> {
        self.finish_expired_sessions(now)?;
        self.conn()
            .query_row("SELECT * FROM user_sessions WHERE status = 'active' ORDER BY id DESC LIMIT 1", [], session_from)
            .optional()
    }

    pub fn session(&self, id: i64) -> Result<Option<Session>> {
        self.conn().query_row("SELECT * FROM user_sessions WHERE id = ?1", [id], session_from).optional()
    }

    pub fn start_session(
        &self,
        kind: SessionKind,
        mode: Mode,
        seconds: i64,
        now: NaiveDateTime,
    ) -> Result<Option<Session>> {
        if self.active_session(now)?.is_some() {
            return Ok(None);
        }
        let name = if kind == SessionKind::Focus { "focus" } else { "break" };
        let conn = self.conn();
        conn.execute(
            "INSERT INTO user_sessions (session_type, duration_seconds, planned_duration_seconds, started_at, ends_at, status, mode)
             VALUES (?1, ?2, ?2, ?3, ?4, 'active', ?5)",
            params![name, seconds, time::text(now), time::text(now + Duration::seconds(seconds)), mode.as_str()],
        )?;
        let id = conn.last_insert_rowid();
        conn.query_row("SELECT * FROM user_sessions WHERE id = ?1", [id], session_from).map(Some)
    }

    pub fn end_session(&self, now: NaiveDateTime) -> Result<Option<Session>> {
        let Some(session) = self.active_session(now)? else { return Ok(None) };
        let actual = time::seconds(session.started_at, now).min(session.planned_seconds);
        self.conn().execute(
            "UPDATE user_sessions SET status = 'ended_early', finished_at = ?1, actual_duration_seconds = ?2 WHERE id = ?3",
            params![time::text(now), actual, session.id],
        )?;
        self.session(session.id)
    }

    /// Forget a session that could not begin.
    pub fn discard_session(&self, id: i64) -> Result<()> {
        self.conn().execute("DELETE FROM user_sessions WHERE id = ?1 AND status = 'active'", [id])?;
        Ok(())
    }

    /// Save what was measured during a finished session. The last words are
    /// judged a moment after the end, so this can happen twice.
    pub fn save_measured(&self, id: i64, value: &Measured) -> Result<()> {
        let available = value.observed > 0 && value.coverage > 0.0;
        let keep = |number: i64| available.then_some(number);
        self.conn().execute(
            "UPDATE user_sessions SET deep_focus_metrics_available = ?2, deep_focus_observed_seconds = ?3,
             deep_focus_observation_coverage = ?4, deep_focus_metrics_complete = ?5,
             deep_focus_focused_seconds = ?6, deep_focus_distracted_seconds = ?7,
             deep_focus_distraction_count = ?8, deep_focus_interruptions = ?9,
             deep_focus_switch_count = ?10, deep_focus_switch_count_complete = ?5
             WHERE id = ?1 AND status != 'active'",
            params![
                id,
                available,
                keep(value.observed),
                available.then_some(value.coverage),
                keep(value.complete.into()),
                keep(value.focused),
                keep(value.distracted),
                keep(value.distractions),
                keep(value.interruptions),
                keep(value.switches),
            ],
        )?;
        Ok(())
    }

    pub fn recent_sessions(&self) -> Result<Vec<Session>> {
        self.conn()
            .prepare(
                "SELECT * FROM user_sessions WHERE session_type = 'focus' AND status != 'active'
                 ORDER BY id DESC LIMIT 10",
            )?
            .query_map([], session_from)?
            .collect()
    }

    /// Focus sessions that started at or after `since` and have ended.
    pub fn sessions_since(&self, since: NaiveDateTime) -> Result<Vec<Session>> {
        self.conn()
            .prepare(
                "SELECT * FROM user_sessions WHERE session_type = 'focus' AND status != 'active'
                 AND started_at >= ?1 ORDER BY id",
            )?
            .query_map([time::text(since)], session_from)?
            .collect()
    }

    pub fn session_totals(&self) -> Result<SessionTotals> {
        self.conn().query_row(
            "SELECT COALESCE(SUM(status = 'completed'), 0), COALESCE(SUM(status = 'ended_early'), 0),
             COALESCE(SUM(CASE WHEN status = 'completed' THEN actual_duration_seconds END), 0),
             CAST(ROUND(COALESCE(AVG(CASE WHEN status = 'completed' THEN actual_duration_seconds END), 0)) AS INTEGER)
             FROM user_sessions WHERE session_type = 'focus'",
            [],
            |row| {
                Ok(SessionTotals {
                    completed: row.get(0)?,
                    ended_early: row.get(1)?,
                    total_seconds: row.get(2)?,
                    average_seconds: row.get(3)?,
                })
            },
        )
    }

    /// Focus sessions that started at or after `since`, as start and end times.
    /// Sessions judged by conversation alone are left out unless asked for.
    pub fn focus_intervals(
        &self,
        since: NaiveDateTime,
        voice_only: bool,
    ) -> Result<Vec<(NaiveDateTime, NaiveDateTime)>> {
        let rows: Vec<(String, String)> = self
            .conn()
            .prepare(
                "SELECT started_at, COALESCE(finished_at, ends_at) FROM user_sessions
                 WHERE session_type = 'focus' AND started_at >= ?1 AND (?2 OR mode != 'voice') ORDER BY started_at",
            )?
            .query_map(params![time::text(since), voice_only], |row| Ok((row.get(0)?, row.get(1)?)))?
            .collect::<Result<_>>()?;
        Ok(rows.iter().filter_map(|(a, b)| Some((time::parse(a)?, time::parse(b)?))).collect())
    }

    // Phones

    pub fn add_device(&self, id: &str, name: &str, token_hash: &str) -> Result<()> {
        self.conn().execute(
            "INSERT INTO devices (id, name, token_hash, paired_at) VALUES (?1, ?2, ?3, ?4)",
            params![id, name, token_hash, time::text(time::now())],
        )?;
        Ok(())
    }

    pub fn device_for_token(&self, token_hash: &str) -> Result<Option<String>> {
        self.conn()
            .query_row(
                "UPDATE devices SET last_seen_at = ?2 WHERE token_hash = ?1 RETURNING id",
                params![token_hash, time::text(time::now())],
                |row| row.get(0),
            )
            .optional()
    }

    pub fn devices(&self) -> Result<Vec<Device>> {
        self.conn()
            .prepare("SELECT id, name, last_seen_at, usage_allowed FROM devices ORDER BY paired_at")?
            .query_map([], |row| {
                Ok(Device { id: row.get(0)?, name: row.get(1)?, last_seen_at: row.get(2)?, usage_allowed: row.get(3)? })
            })?
            .collect()
    }

    pub fn set_usage_allowed(&self, id: &str, allowed: bool) -> Result<()> {
        self.conn().execute("UPDATE devices SET usage_allowed = ?2 WHERE id = ?1", params![id, allowed])?;
        Ok(())
    }

    /// Every phone app seen, as package and name.
    pub fn phone_apps(&self) -> Result<Vec<(String, String)>> {
        self.conn()
            .prepare("SELECT package, MAX(app_label) FROM mobile_usage GROUP BY package")?
            .query_map([], |row| Ok((row.get(0)?, row.get(1)?)))?
            .collect()
    }

    /// Revoke a phone; its uploaded usage is deleted with it.
    pub fn remove_device(&self, id: &str) -> Result<bool> {
        Ok(self.conn().execute("DELETE FROM devices WHERE id = ?1", [id])? == 1)
    }

    /// Store an upload once; repeating it after a lost reply is harmless.
    pub fn save_phone_use(&self, device: &str, records: &[(String, PhoneUse)]) -> Result<()> {
        let mut conn = self.conn();
        let tx = conn.transaction()?;
        for (id, item) in records {
            tx.execute(
                "INSERT INTO mobile_usage (device_id, record_id, package, app_label, started_at_ms, duration_seconds, state)
                 VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7) ON CONFLICT(device_id, record_id) DO UPDATE SET
                 duration_seconds = MAX(duration_seconds, excluded.duration_seconds), state = excluded.state",
                params![
                    device,
                    id,
                    item.package,
                    item.label,
                    item.started_ms,
                    item.seconds,
                    item.state.map(State::as_str)
                ],
            )?;
        }
        tx.commit()
    }

    pub fn phone_use(&self, start_ms: i64, end_ms: i64) -> Result<Vec<PhoneUse>> {
        self.conn()
            .prepare_cached(
                "SELECT package, app_label, started_at_ms, duration_seconds, state FROM mobile_usage
                 WHERE started_at_ms + duration_seconds * 1000 > ?1 AND started_at_ms < ?2 ORDER BY started_at_ms",
            )?
            .query_map([start_ms, end_ms], |row| {
                Ok(PhoneUse {
                    package: row.get(0)?,
                    label: row.get(1)?,
                    started_ms: row.get(2)?,
                    seconds: row.get(3)?,
                    state: row.get::<_, Option<String>>(4)?.and_then(|state| State::parse(&state)),
                })
            })?
            .collect()
    }

    // Export

    /// Every stored record as JSON, leaving out window titles and phone tokens.
    pub fn export(&self) -> Result<serde_json::Value> {
        let conn = self.conn();
        let rows = |sql: &str| -> Result<Vec<serde_json::Value>> {
            let mut query = conn.prepare(sql)?;
            let names: Vec<String> = query.column_names().map(String::from).collect();
            query
                .query_map([], |row| {
                    let mut object = serde_json::Map::new();
                    for (index, name) in names.iter().enumerate() {
                        use rusqlite::types::ValueRef::*;
                        let value = match row.get_ref(index)? {
                            Integer(number) => number.into(),
                            Real(number) => number.into(),
                            Text(text) => String::from_utf8_lossy(text).into(),
                            Null | Blob(_) => serde_json::Value::Null,
                        };
                        object.insert(name.clone(), value);
                    }
                    Ok(object.into())
                })?
                .collect()
        };
        Ok(serde_json::json!({
            "activity_records": rows(
                "SELECT id, process, start_time, end_time, duration_seconds FROM activity_log ORDER BY id")?,
            "user_sessions": rows("SELECT * FROM user_sessions ORDER BY id")?,
            "conversations": rows("SELECT * FROM conversations ORDER BY id")?,
            "mobile_usage": rows(
                "SELECT record_id, device_id, package, app_label, started_at_ms, duration_seconds
                 FROM mobile_usage ORDER BY started_at_ms, record_id")?,
        }))
    }

    #[cfg(test)]
    pub fn memory() -> Db {
        Db::prepare(Connection::open_in_memory().unwrap()).unwrap()
    }

    #[cfg(test)]
    pub fn insert(&self, process: &str, title: &str, start: &str, seconds: i64) {
        let end = time::parse(start).unwrap() + Duration::seconds(seconds);
        self.conn()
            .execute(
                "INSERT INTO activity_log (process, window_title, start_time, end_time, duration_seconds) VALUES (?1, ?2, ?3, ?4, ?5)",
                params![process, title, start, time::text(end), seconds],
            )
            .unwrap();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn at(text: &str) -> NaiveDateTime {
        time::parse(&format!("2026-05-04T{text}")).unwrap()
    }

    #[test]
    fn activity_extends_then_changes() {
        let db = Db::memory();
        for second in 0..10 {
            db.log_activity("a.exe", "A", at("09:00:00") + Duration::seconds(second)).unwrap();
        }
        db.log_activity("b.exe", "B", at("09:00:10")).unwrap();
        let rows = db.activity_since(None).unwrap();
        assert_eq!(rows.len(), 1, "the new record has no measured time yet");
        assert_eq!(rows[0].seconds, 10);
    }

    #[test]
    fn sleep_is_not_counted() {
        let db = Db::memory();
        db.log_activity("a.exe", "A", at("09:00:00")).unwrap();
        db.log_activity("a.exe", "A", at("09:00:20")).unwrap();
        db.log_activity("a.exe", "A", at("11:00:00")).unwrap();
        db.close_activity(None).unwrap();
        let rows = db.activity_since(None).unwrap();
        assert_eq!((rows.len(), rows[0].seconds), (1, 20));
    }

    #[test]
    fn time_away_is_removed_from_the_open_record() {
        let db = Db::memory();
        for minute in 0..=6 {
            for second in [0, 25, 50] {
                db.log_activity("a.exe", "A", at("09:00:00") + Duration::seconds(minute * 60 + second)).unwrap();
            }
        }
        db.close_activity(Some(at("09:01:00"))).unwrap();
        assert_eq!(db.activity_since(None).unwrap()[0].seconds, 60);
    }

    #[test]
    fn sessions_complete_end_early_and_never_overlap() {
        let db = Db::memory();
        let first = db.start_session(SessionKind::Focus, Mode::Apps, 1500, at("09:00:00")).unwrap().unwrap();
        assert!(db.start_session(SessionKind::Break, Mode::Apps, 300, at("09:01:00")).unwrap().is_none());
        assert!(db.active_session(at("09:25:00")).unwrap().is_none());
        assert!(db.session(first.id).unwrap().unwrap().completed);
        db.start_session(SessionKind::Focus, Mode::Apps, 1500, at("10:00:00")).unwrap();
        let ended = db.end_session(at("10:10:00")).unwrap().unwrap();
        assert_eq!((ended.completed, ended.actual_seconds), (false, 600));
        let totals = db.session_totals().unwrap();
        assert_eq!((totals.completed, totals.ended_early, totals.total_seconds), (1, 1, 1500));
    }

    #[test]
    fn the_latest_measurement_is_kept() {
        let db = Db::memory();
        let id = db.start_session(SessionKind::Focus, Mode::Apps, 60, at("09:00:00")).unwrap().unwrap().id;
        db.finish_expired_sessions(at("09:02:00")).unwrap();
        let value = Measured { observed: 60, focused: 60, coverage: 1.0, ..Default::default() };
        db.save_measured(id, &value).unwrap();
        assert_eq!(db.session(id).unwrap().unwrap().score, Some(100));
        db.save_measured(id, &Measured { focused: 30, distracted: 30, distractions: 2, ..value }).unwrap();
        let session = db.session(id).unwrap().unwrap();
        assert_eq!((session.distractions, session.score), (Some(2), Some(50)));
    }

    #[test]
    fn an_old_database_is_upgraded_in_place() {
        let conn = Connection::open_in_memory().unwrap();
        conn.execute_batch(
            "CREATE TABLE user_sessions (id INTEGER PRIMARY KEY, session_type TEXT NOT NULL,
             duration_seconds INTEGER NOT NULL, started_at TEXT NOT NULL, ends_at TEXT NOT NULL,
             finished_at TEXT, status TEXT NOT NULL);
             INSERT INTO user_sessions VALUES (1, 'focus', 1500, '2026-01-01T09:00:00',
             '2026-01-01T09:25:00', '2026-01-01T09:10:00', 'ended_early');",
        )
        .unwrap();
        let session = Db::prepare(conn).unwrap().session(1).unwrap().unwrap();
        assert_eq!((session.planned_seconds, session.actual_seconds), (1500, 600));
        assert_eq!((session.mode, session.score), (Mode::Apps, None));
    }

    #[test]
    fn exports_leave_out_titles_and_tokens() {
        let db = Db::memory();
        db.insert("a.exe", "Private title", "2026-05-04T09:00:00", 60);
        db.add_device("d", "Phone", "secret-hash").unwrap();
        let text = db.export().unwrap().to_string();
        assert!(text.contains("a.exe") && !text.contains("Private title") && !text.contains("secret-hash"));
    }
}
