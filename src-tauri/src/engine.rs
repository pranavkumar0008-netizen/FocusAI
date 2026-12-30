//! The live state of FocusAI, updated once a second.

use std::collections::HashMap;
use std::sync::{Mutex, MutexGuard};

use chrono::{Duration, NaiveDateTime};
use serde::Serialize;
use ts_rs::TS;

use crate::agent::{self, Earlier, Period, Records, Report};
use crate::browser::BrowserContext;
use crate::classify::{self, RuleKind, Rules, State, Target};
use crate::coach::{Coach, Now, Suggestion};
use crate::db::{self, Db, Measured, Mode, Preferences, Session, SessionKind};
use crate::history::{
    self, AppTime, Averages, HEATMAP_DAYS, Outlook, Patterns, PcDay, PhoneDay, Recorded, Run, Span, Split, Trends,
};
use crate::sensor::Window;
use crate::time;

/// A window counts once it has stayed in front this long, so passing over a
/// window with Alt+Tab is not a switch.
const SETTLE_SECONDS: i64 = 3;
const AWAY_SECONDS: i64 = 5 * 60;
const AWAY_FROM_MEDIA_SECONDS: i64 = 45 * 60;
const SAVE_EVERY_SECONDS: i64 = 5;
/// Samples further apart than this mean the PC slept.
const MAX_SAMPLE_GAP_MS: i64 = 3500;
const PATTERN_SECONDS: i64 = 60;

#[derive(Debug, thiserror::Error)]
pub enum Error {
    #[error("FocusAI could not read or save its data. Please try again.")]
    Data(#[from] rusqlite::Error),
    #[error("{0}")]
    Message(String),
}

impl Error {
    pub fn text(message: impl Into<String>) -> Self {
        Error::Message(message.into())
    }
}

impl Serialize for Error {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> std::result::Result<S::Ok, S::Error> {
        if let Error::Data(cause) = self {
            tracing::error!("Database error: {cause}");
        }
        serializer.serialize_str(&self.to_string())
    }
}

pub type Result<T> = std::result::Result<T, Error>;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, TS)]
#[serde(rename_all = "lowercase")]
#[ts(export)]
pub enum Status {
    #[default]
    Paused,
    Starting,
    Away,
    Active,
}

/// Everything on screen that changes from second to second.
#[derive(Clone, Debug, PartialEq, Serialize, TS)]
#[ts(export)]
pub struct Live {
    pub status: Status,
    /// The app in front, and what it counts as. Only while active.
    pub app: Option<String>,
    pub state: Option<State>,
    pub target: Option<Target>,
    pub session: Option<Session>,
    /// Counts for the running focus session, once anything has been observed.
    #[ts(type = "number | null")]
    pub distractions: Option<i64>,
    #[ts(type = "number | null")]
    pub switches: Option<i64>,
    /// The running session's focus score, from 0 to 100, after its first minute.
    #[ts(type = "number | null")]
    pub score: Option<i64>,
    /// Whether the microphone is on, and what has been heard this session:
    /// talk about work, unclear talk, and chit-chat.
    pub microphone: bool,
    pub talk: Split,
    pub last_talk: Option<State>,
    /// The focus session that just finished, until the user moves on.
    pub finished: Option<Session>,
    pub suggestion: Option<Suggestion>,
}

#[derive(Clone, Debug, Serialize, TS)]
#[ts(export)]
pub struct Day {
    pub pc: PcDay,
    pub phone: PhoneDay,
}

#[derive(Clone, Debug, Serialize, TS)]
#[ts(export)]
pub struct Insights {
    pub trends: Trends,
    pub averages: Averages,
    pub apps: Vec<AppTime>,
    pub outlook: Outlook,
}

#[derive(Clone, Debug, Serialize, TS)]
#[ts(export)]
pub struct Recent {
    pub apps: Vec<String>,
    pub state: State,
    pub start: NaiveDateTime,
    #[ts(type = "number")]
    pub seconds: i64,
}

/// Something worth a Windows notification.
#[derive(Clone, Debug, PartialEq)]
pub enum Notice {
    Suggestion(String),
    SessionDone(SessionKind),
    /// A phone, by name, turned this PC's microphone on.
    ListeningFor(String),
}

struct Tracker {
    session: Session,
    began: NaiveDateTime,
    last: Option<(NaiveDateTime, State)>,
    apps: Vec<Span>,
    talk: Vec<Span>,
    phone: Vec<Span>,
    switches: i64,
}

impl Tracker {
    fn new(session: Session, now: NaiveDateTime) -> Self {
        Tracker { session, began: now, last: None, apps: Vec::new(), talk: Vec::new(), phone: Vec::new(), switches: 0 }
    }

    fn observe(&mut self, now: NaiveDateTime, state: State, switched: bool) {
        self.switches += i64::from(switched);
        let Some((start, before)) = self.last.replace((now, state)) else { return };
        if !(0..=MAX_SAMPLE_GAP_MS).contains(&(now - start).num_milliseconds()) {
            return;
        }
        match self.apps.last_mut() {
            Some(span) if span.state == before && span.end == start => span.end = now,
            _ => self.apps.push(Span { start, end: now, state: before }),
        }
    }

    fn result(&self, actual_seconds: i64) -> Measured {
        let mut spans: Vec<Span> = Vec::new();
        for span in history::combined(&self.apps, &self.talk, &self.phone) {
            match spans.last_mut() {
                Some(last) if last.state == span.state && last.end == span.start => last.end = span.end,
                _ => spans.push(span),
            }
        }
        let totals = history::add_up(&spans);
        let observed = totals.total();
        let coverage = if actual_seconds > 0 { (observed as f64 / actual_seconds as f64).min(1.0) } else { 0.0 };
        let follows = |pair: &&[Span]| {
            pair[0].state == State::Focused && pair[1].state == State::Distracted && pair[0].end == pair[1].start
        };
        Measured {
            observed,
            focused: totals.focused,
            distracted: totals.distracted,
            distractions: spans.iter().filter(|span| span.state == State::Distracted).count() as i64,
            interruptions: spans.windows(2).filter(follows).count() as i64,
            switches: self.switches,
            coverage,
            complete: coverage >= 0.8 && time::seconds(self.session.started_at, self.began) <= 2,
        }
    }
}

#[derive(Default)]
struct Inner {
    preferences: Option<Preferences>,
    rules: Rules,
    status: Status,
    /// The settled window and when each part of it was last saved.
    window: Option<Window>,
    saved: Option<NaiveDateTime>,
    settling: Option<(Window, NaiveDateTime)>,
    state: Option<State>,
    tracker: Option<Tracker>,
    /// The focus session before, which may still get its last words judged.
    ended: Option<Tracker>,
    finished: Option<Session>,
    microphone: bool,
    coach: Coach,
    patterns: Option<(NaiveDateTime, Patterns)>,
    cleaned: Option<chrono::NaiveDate>,
    notices: Vec<Notice>,
}

pub struct Engine {
    pub db: Db,
    pub browser: BrowserContext,
    inner: Mutex<Inner>,
}

impl Engine {
    pub fn new(db: Db) -> Result<Self> {
        // A record left open by a crash ends where it was last seen.
        db.close_activity(None)?;
        let engine = Engine { db, browser: BrowserContext::default(), inner: Mutex::default() };
        engine.reload_rules()?;
        let preferences = engine.db.preferences()?;
        engine.inner().preferences = Some(preferences);
        Ok(engine)
    }

    fn inner(&self) -> MutexGuard<'_, Inner> {
        self.inner.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    fn reload_rules(&self) -> Result<()> {
        let rules = Rules::new(self.db.rules()?.into_iter().map(|rule| (rule.kind, rule.pattern, rule.state)));
        let mut inner = self.inner();
        inner.rules = rules;
        inner.patterns = None;
        Ok(())
    }

    pub fn rules(&self) -> Rules {
        self.inner().rules.clone()
    }

    pub fn monitoring(&self) -> bool {
        self.inner().preferences.as_ref().is_some_and(|values| values.monitoring)
    }

    /// Take one sample. `window` and `idle` are only used while monitoring.
    pub fn tick(&self, now: NaiveDateTime, window: Option<Window>, idle: i64) -> Result<Vec<Notice>> {
        let mut inner = self.inner();
        let inner = &mut *inner;
        let mut notices = std::mem::take(&mut inner.notices);
        let Some(preferences) = inner.preferences.clone() else { return Ok(notices) };
        if inner.cleaned != Some(now.date()) {
            self.db.delete_expired(preferences.retention_days, now)?;
            inner.cleaned = Some(now.date());
        }

        let session = self.db.active_session(now)?;
        if session.as_ref().map(|item| item.id) != inner.tracker.as_ref().map(|item| item.session.id) {
            if let Some(kind) = self.finish_tracking(inner, now)? {
                notices.push(Notice::SessionDone(kind));
            }
            inner.tracker = session.clone().map(|session| Tracker::new(session, now));
        }

        let apps_hidden = session.as_ref().is_some_and(|session| session.mode == Mode::Voice);
        if apps_hidden && inner.window.is_some() {
            self.db.close_activity(Some(now))?;
            self.forget_window(inner, preferences.monitoring);
        }
        let switched =
            if preferences.monitoring && !apps_hidden { self.observe(inner, now, window, idle)? } else { false };
        let state = inner.state.filter(|_| inner.status == Status::Active);
        if let (Some(tracker), Some(state)) = (&mut inner.tracker, state) {
            tracker.observe(now, state, switched);
        }

        if inner.patterns.as_ref().is_none_or(|(at, _)| (now - *at).num_seconds() >= PATTERN_SECONDS) {
            inner.patterns = Some((now, history::patterns(&self.db.activity_since(None)?, &inner.rules)));
        }
        let usual = inner.patterns.as_ref().map(|(_, patterns)| patterns).cloned().unwrap_or_default();
        let app = inner.window.as_ref().map(|window| window.process.clone()).unwrap_or_default();
        let current = state.map(|state| Now { app: &app, state, idle, at: now });
        match &current {
            Some(current) => inner.coach.observe(current),
            None if inner.status != Status::Active => inner.coach.pause(),
            None => {}
        }
        if let Some(suggestion) = inner.coach.advise(current.as_ref(), &usual, session.is_some(), now)
            && suggestion.urgent
        {
            notices.push(Notice::Suggestion(suggestion.message));
        }
        Ok(notices)
    }

    /// Start over with the window in front, as when monitoring is turned on.
    fn forget_window(&self, inner: &mut Inner, monitoring: bool) {
        inner.window = None;
        inner.state = None;
        inner.settling = None;
        inner.status = if monitoring { Status::Starting } else { Status::Paused };
    }

    /// Record the window in front. Returns whether the user changed app.
    fn observe(&self, inner: &mut Inner, now: NaiveDateTime, window: Option<Window>, idle: i64) -> Result<bool> {
        let locked = window.as_ref().is_none_or(|window| window.process.eq_ignore_ascii_case("LockApp.exe"));
        let media = window.as_ref().is_some_and(|window| classify::is_media(&window.process, &window.title));
        let limit = if media { AWAY_FROM_MEDIA_SECONDS } else { AWAY_SECONDS };
        if locked || idle >= limit {
            if inner.window.take().is_some() {
                // Time spent away was already saved, so take it back out.
                self.db.close_activity(Some(now - Duration::seconds(if locked { 0 } else { idle })))?;
            }
            inner.settling = None;
            inner.state = None;
            // Windows briefly has no front window while switching between them.
            if idle >= limit || inner.status != Status::Active {
                inner.status = Status::Away;
            }
            return Ok(false);
        }
        let Some(window) = window else { return Ok(false) };

        let mut switched = false;
        if inner.window.as_ref() != Some(&window) {
            let same_app = inner.window.as_ref().is_some_and(|settled| settled.process == window.process);
            let since = match &inner.settling {
                Some((candidate, since)) if *candidate == window => *since,
                _ => now,
            };
            // A new title in the same app is not a switch and needs no wait.
            if same_app || inner.window.is_none() || (now - since).num_seconds() >= SETTLE_SECONDS {
                switched = inner.window.is_some() && !same_app;
                inner.window = Some(window);
                inner.settling = None;
                inner.saved = None;
            } else {
                inner.settling = Some((window, since));
            }
        } else {
            inner.settling = None;
        }
        let Some(settled) = &inner.window else { return Ok(false) };
        if inner.saved.is_none_or(|at| (now - at).num_seconds() >= SAVE_EVERY_SECONDS || at > now) {
            self.db.log_activity(&settled.process, &settled.title, now)?;
            inner.saved = Some(now);
        }
        let mut state = inner.rules.classify(&settled.process, &settled.title);
        if state == State::Neutral && settled.process.eq_ignore_ascii_case("chrome.exe") {
            // The optional extension can name a site its title doesn't mention.
            state = self.browser.state().unwrap_or(state);
        }
        inner.state = Some(state);
        inner.status = Status::Active;
        Ok(switched)
    }

    /// Save what was measured. Returns the kind of timer if it ran to the end.
    fn finish_tracking(&self, inner: &mut Inner, now: NaiveDateTime) -> Result<Option<SessionKind>> {
        let Some(tracker) = inner.tracker.take() else { return Ok(None) };
        let Some(session) = self.db.session(tracker.session.id)? else { return Ok(None) };
        if session.kind == SessionKind::Focus {
            self.db.save_measured(session.id, &tracker.result(session.actual_seconds))?;
            if session.completed {
                inner.coach.session_completed(session.actual_seconds, now);
            }
            inner.finished = self.db.session(session.id)?;
            inner.ended = Some(tracker);
        }
        Ok(session.completed.then_some(session.kind))
    }

    /// The session that wants the microphone, if any.
    pub fn listens(&self) -> Option<i64> {
        let inner = self.inner();
        inner.tracker.as_ref().filter(|tracker| tracker.session.mode.listens()).map(|tracker| tracker.session.id)
    }

    pub fn set_microphone(&self, on: bool) {
        self.inner().microphone = on;
    }

    /// Count a stretch of conversation. This can arrive just after the end.
    pub fn hear(&self, session: i64, talk: Span) -> Result<()> {
        let mut inner = self.inner();
        let inner = &mut *inner;
        let running = inner.tracker.as_mut().filter(|tracker| tracker.session.id == session);
        let over = running.is_none();
        let Some(tracker) = running.or(inner.ended.as_mut().filter(|tracker| tracker.session.id == session)) else {
            return Ok(());
        };
        let Some(saved) = self.db.session(session)? else { return Ok(()) };
        let end = if over { saved.started_at + Duration::seconds(saved.actual_seconds) } else { saved.ends_at };
        let talk = Span { start: talk.start.max(saved.started_at), end: talk.end.min(end), ..talk };
        if talk.start >= talk.end {
            return Ok(());
        }
        self.db.save_talk(session, &talk)?;
        tracker.talk.push(talk);
        if over {
            self.db.save_measured(session, &tracker.result(saved.actual_seconds))?;
            if inner.finished.as_ref().is_some_and(|finished| finished.id == session) {
                inner.finished = self.db.session(session)?;
            }
        }
        Ok(())
    }

    /// Show a notification at the next sample.
    pub fn announce(&self, notice: Notice) {
        self.inner().notices.push(notice);
    }

    /// Phone use that counts towards the score, from `since` on.
    fn phone_spans(&self, since: NaiveDateTime, now: NaiveDateTime, rules: &Rules) -> Result<Vec<Span>> {
        let records = self.db.phone_use(time::epoch_ms(since), time::epoch_ms(now))?;
        let focus = self.db.focus_intervals(since - Duration::days(1), false)?;
        Ok(history::phone_spans(&records, &focus, rules, now))
    }

    fn recorded(&self, since: NaiveDateTime, now: NaiveDateTime, rules: &Rules) -> Result<Recorded> {
        Ok(Recorded {
            activity: self.db.activity_since(Some(since))?,
            talk: self.db.talk_since(since)?,
            phone: self.phone_spans(since, now, rules)?,
        })
    }

    /// Count newly synced phone use in the sessions it overlaps. Phones sync
    /// every few minutes at best, so some of those have already ended.
    pub fn phone_synced(&self, from: NaiveDateTime, to: NaiveDateTime, now: NaiveDateTime) -> Result<()> {
        let mut inner = self.inner();
        let inner = &mut *inner;
        let since = from - Duration::days(1);
        let phone = self.phone_spans(since, now, &inner.rules)?;
        if let Some(tracker) = &mut inner.tracker {
            tracker.phone = history::within(&phone, tracker.session.started_at, now);
        }
        for session in self.db.sessions_since(since)? {
            let (start, end) = (session.started_at, session.started_at + Duration::seconds(session.actual_seconds));
            let used = history::within(&phone, start, end);
            if used.is_empty() || end <= from || start >= to {
                continue;
            }
            let id = session.id;
            let measured = match inner.ended.as_mut().filter(|tracker| tracker.session.id == id) {
                Some(tracker) => {
                    tracker.phone = used;
                    tracker.result(session.actual_seconds)
                }
                // Its details are gone from memory, so read them back.
                None => {
                    let apps = history::app_spans(&self.db.activity_since(Some(start))?, &inner.rules);
                    let tracker = Tracker {
                        apps: history::within(&apps, start, end),
                        talk: history::within(&self.db.talk_since(start)?, start, end),
                        phone: used,
                        switches: session.switches.unwrap_or(0),
                        ..Tracker::new(session.clone(), start)
                    };
                    tracker.result(session.actual_seconds)
                }
            };
            self.db.save_measured(id, &measured)?;
            if inner.finished.as_ref().is_some_and(|finished| finished.id == id) {
                inner.finished = self.db.session(id)?;
            }
        }
        Ok(())
    }

    pub fn live(&self) -> Live {
        let inner = self.inner();
        let active = inner.window.as_ref().filter(|_| inner.status == Status::Active);
        let measured = inner.tracker.as_ref().map(|tracker| tracker.result(0)).filter(|value| value.observed > 0);
        let talk = inner.tracker.as_ref().map(|tracker| tracker.talk.as_slice()).unwrap_or_default();
        Live {
            status: inner.status,
            app: active.map(|window| window.process.clone()),
            state: active.and(inner.state),
            target: active.and_then(|window| classify::target(&window.process, &window.title)),
            session: inner.tracker.as_ref().map(|tracker| tracker.session.clone()),
            distractions: measured.as_ref().map(|value| value.distractions),
            switches: measured.as_ref().map(|value| value.switches),
            score: measured.as_ref().and_then(|value| value.split().score()),
            microphone: inner.microphone,
            talk: history::add_up(talk),
            last_talk: talk.last().map(|talk| talk.state),
            finished: inner.finished.clone(),
            suggestion: inner.coach.current().cloned(),
        }
    }

    // Actions

    pub fn start(&self, kind: SessionKind, mode: Mode, minutes: i64, now: NaiveDateTime) -> Result<Session> {
        let session = self
            .db
            .start_session(kind, mode, minutes * 60, now)?
            .ok_or_else(|| Error::text("A timer is already running."))?;
        let mut inner = self.inner();
        self.finish_tracking(&mut inner, now)?;
        inner.finished = None;
        inner.tracker = Some(Tracker::new(session.clone(), now));
        Ok(session)
    }

    /// Undo a start, when the microphone it needs can't be opened.
    pub fn discard(&self, id: i64) -> Result<()> {
        let mut inner = self.inner();
        self.db.discard_session(id)?;
        inner.tracker = inner.tracker.take().filter(|tracker| tracker.session.id != id);
        Ok(())
    }

    pub fn end(&self, now: NaiveDateTime) -> Result<()> {
        let ended = self.db.end_session(now)?;
        self.finish_tracking(&mut self.inner(), now)?;
        ended.map(|_| ()).ok_or_else(|| Error::text("The timer has already finished."))
    }

    pub fn clear_finished(&self) {
        self.inner().finished = None;
    }

    pub fn answer(&self, id: u32, accepted: bool, now: NaiveDateTime) -> Result<()> {
        let found = self.inner().coach.answer(id, accepted, now);
        found.then_some(()).ok_or_else(|| Error::text("That suggestion has expired."))
    }

    pub fn preferences(&self) -> Result<Preferences> {
        Ok(self.db.preferences()?)
    }

    pub fn save_preferences(&self, values: Preferences, now: NaiveDateTime) -> Result<Preferences> {
        if !db::RETENTION_DAYS.contains(&values.retention_days) || !db::FOCUS_MINUTES.contains(&values.focus_minutes) {
            return Err(Error::text("Choose one of the available options."));
        }
        let mut inner = self.inner();
        self.db.save_preferences(&values)?;
        let before = inner.preferences.replace(values.clone());
        if before.as_ref().is_none_or(|before| before.monitoring != values.monitoring) {
            self.db.close_activity(Some(now))?;
            self.forget_window(&mut inner, values.monitoring);
        }
        if before.is_none_or(|before| before.retention_days != values.retention_days) {
            self.db.delete_expired(values.retention_days, now)?;
            inner.patterns = None;
        }
        Ok(values)
    }

    pub fn save_rule(&self, kind: RuleKind, pattern: &str, state: Option<State>) -> Result<()> {
        let pattern = pattern.split_whitespace().collect::<Vec<_>>().join(" ").to_lowercase();
        if pattern.is_empty() || pattern.chars().count() > 80 {
            return Err(Error::text("Enter a name of up to 80 characters."));
        }
        self.db.save_rule(kind, &pattern, state)?;
        self.reload_rules()
    }

    pub fn delete_activity(&self) -> Result<usize> {
        let mut inner = self.inner();
        let count = self.db.delete_activity()?;
        inner.window = None;
        inner.settling = None;
        inner.patterns = None;
        inner.coach.reset();
        self.browser.clear();
        Ok(count)
    }

    /// Stop cleanly so the last seconds are kept.
    pub fn close(&self) {
        if let Err(cause) = self.db.close_activity(Some(time::now())) {
            tracing::warn!("The last activity could not be closed: {cause}");
        }
    }

    // Views

    pub fn day(&self, now: NaiveDateTime) -> Result<Day> {
        let rules = self.rules();
        let recorded = self.recorded(time::midnight(now), now, &rules)?;
        Ok(Day { pc: history::pc_day(&recorded, &rules, now), phone: self.phone_day(now)? })
    }

    pub fn phone_day(&self, now: NaiveDateTime) -> Result<PhoneDay> {
        let midnight = time::midnight(now);
        let end = time::epoch_ms(midnight + Duration::days(1));
        let records = self.db.phone_use(time::epoch_ms(midnight), end)?;
        let focus = self.db.focus_intervals(midnight, true)?;
        let pc = self.db.activity_since(Some(midnight))?;
        Ok(history::phone_day(&records, &focus, &pc, &self.rules(), now))
    }

    /// The user's own categories for phone apps, so the phone can follow them.
    pub fn phone_categories(&self) -> Result<HashMap<String, State>> {
        let rules = self.rules();
        let seen = self.db.phone_apps()?;
        let own = seen
            .iter()
            .filter_map(|(package, name)| rules.phone_rule(package, name).map(|state| (package.to_lowercase(), state)));
        let chosen =
            self.db.rules()?.into_iter().filter(|rule| {
                rule.kind == RuleKind::App && rule.pattern.contains('.') && !rule.pattern.ends_with(".exe")
            });
        Ok(chosen.map(|rule| (rule.pattern, rule.state)).chain(own).collect())
    }

    /// What the agent makes of today, or of the last seven days.
    pub fn report(&self, period: Period, now: NaiveDateTime) -> Result<Report> {
        let rules = self.rules();
        let days = |count| Duration::days(count);
        let today = time::midnight(now);
        let from = if period == Period::Today { today } else { today - days(6) };
        let recorded = self.recorded(from - days(7), now, &rules)?;
        let time_in = |from, to| history::pc_time(&recorded, &rules, from, to);

        let earlier = match period {
            // The last day with enough on it, so Monday looks back to Friday.
            Period::Today => (1..=7).find_map(|ago| {
                let start = today - days(ago);
                let pc = time_in(start, start + days(1));
                let name = if ago == 1 { "yesterday".into() } else { start.format("on %A").to_string() };
                agent::enough(&pc).then_some(Earlier { name, pc })
            }),
            Period::Week => {
                let pc = time_in(from - days(7), from);
                agent::enough(&pc).then_some(Earlier { name: "in the 7 days before".into(), pc })
            }
        };
        let records = Records {
            pc: time_in(from, now),
            hours: history::hours(&recorded, &rules, from, now),
            sessions: self.db.sessions_since(from)?,
        };
        Ok(agent::report(period, &records, earlier.as_ref()))
    }

    pub fn insights(&self, now: NaiveDateTime) -> Result<Insights> {
        let rules = self.rules();
        let since = time::midnight(now) - Duration::days(HEATMAP_DAYS - 1);
        let trends = history::trends(&self.recorded(since, now, &rules)?, &rules, now);
        let patterns = history::patterns(&self.db.activity_since(None)?, &rules);
        let outlook = patterns.outlook(now, self.live().state);
        Ok(Insights { trends, averages: patterns.averages, apps: patterns.apps, outlook })
    }

    pub fn recent(&self, now: NaiveDateTime) -> Result<Vec<Recent>> {
        let records = self.db.activity_since(Some(now - Duration::days(2)))?;
        let runs = history::runs(&records, &self.rules());
        let name = |mut run: Run| {
            let mut seen = std::collections::HashSet::new();
            run.apps.retain(|app| seen.insert(app.to_lowercase()));
            Recent { apps: run.apps, state: run.state, start: run.start, seconds: run.seconds }
        };
        Ok(runs.into_iter().rev().take(12).map(name).collect())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::db::PhoneUse;

    struct Pc {
        engine: Engine,
        now: NaiveDateTime,
    }

    impl Pc {
        fn new() -> Self {
            let pc =
                Pc { engine: Engine::new(Db::memory()).unwrap(), now: time::parse("2026-05-04T09:00:00").unwrap() };
            pc.monitor(true);
            pc
        }

        fn monitor(&self, monitoring: bool) {
            let values = Preferences { monitoring, ..self.engine.preferences().unwrap() };
            self.engine.save_preferences(values, self.now).unwrap();
        }

        fn using(&mut self, process: &str, title: &str, seconds: i64) -> Vec<Notice> {
            self.pass(Some(Window { process: process.into(), title: title.into() }), seconds, 0)
        }

        fn pass(&mut self, window: Option<Window>, seconds: i64, idle_from: i64) -> Vec<Notice> {
            let mut notices = Vec::new();
            for second in 1..=seconds {
                self.now += Duration::seconds(1);
                let idle = if idle_from > 0 { idle_from + second } else { 0 };
                notices.extend(self.engine.tick(self.now, window.clone(), idle).unwrap());
            }
            notices
        }
    }

    #[test]
    fn nothing_is_recorded_while_paused() {
        let mut pc = Pc::new();
        pc.monitor(false);
        pc.using("code.exe", "", 60);
        assert_eq!(pc.engine.live().status, Status::Paused);
        assert!(pc.engine.db.activity_since(None).unwrap().is_empty());
    }

    #[test]
    fn passing_over_a_window_is_not_a_switch() {
        let mut pc = Pc::new();
        pc.engine.start(SessionKind::Focus, Mode::Apps, 25, pc.now).unwrap();
        pc.using("code.exe", "", 60);
        pc.using("steam.exe", "", 2);
        pc.using("code.exe", "", 10);
        assert_eq!((pc.engine.live().switches, pc.engine.live().distractions), (Some(0), Some(0)));
        pc.using("steam.exe", "", 10);
        let live = pc.engine.live();
        assert_eq!((live.switches, live.distractions, live.state), (Some(1), Some(1), Some(State::Distracted)));
    }

    #[test]
    fn time_away_is_not_counted() {
        let mut pc = Pc::new();
        pc.using("code.exe", "", 120);
        let window = Some(Window { process: "code.exe".into(), title: String::new() });
        pc.pass(window, 400, 1);
        assert_eq!(pc.engine.live().status, Status::Away);
        let focused = pc.engine.day(pc.now).unwrap().pc.totals.focused;
        assert!((110..=125).contains(&focused), "{focused}");
        pc.using("code.exe", "", 5);
        assert_eq!(pc.engine.live().status, Status::Active);
    }

    #[test]
    fn watching_a_lecture_is_not_being_away() {
        let mut pc = Pc::new();
        let window =
            Some(Window { process: "chrome.exe".into(), title: "Rust lecture - YouTube - Google Chrome".into() });
        pc.pass(window, 1200, 1);
        assert_eq!((pc.engine.live().status, pc.engine.live().state), (Status::Active, Some(State::Focused)));
    }

    #[test]
    fn a_full_session_is_measured_and_announced() {
        let mut pc = Pc::new();
        pc.engine.start(SessionKind::Focus, Mode::Apps, 25, pc.now).unwrap();
        pc.using("code.exe", "", 1200);
        let notices = pc.using("steam.exe", "", 301);
        assert!(notices.contains(&Notice::SessionDone(SessionKind::Focus)));
        let live = pc.engine.live();
        let finished = live.finished.unwrap();
        assert!(live.session.is_none() && finished.completed);
        assert_eq!((finished.distractions, finished.switches), (Some(1), Some(1)));
        assert!(finished.coverage.unwrap() > 0.99);
        assert!(live.suggestion.unwrap().message.contains("break"));
    }

    #[test]
    fn ending_early_saves_what_was_seen() {
        let mut pc = Pc::new();
        pc.engine.start(SessionKind::Focus, Mode::Apps, 45, pc.now).unwrap();
        assert!(pc.engine.start(SessionKind::Break, Mode::Apps, 5, pc.now).is_err());
        pc.using("code.exe", "", 600);
        pc.engine.end(pc.now).unwrap();
        let finished = pc.engine.live().finished.unwrap();
        assert_eq!((finished.completed, finished.actual_seconds, finished.distractions), (false, 600, Some(0)));
        assert!(pc.engine.end(pc.now).is_err());
        pc.engine.clear_finished();
        assert!(pc.engine.live().finished.is_none());
    }

    fn talk(pc: &Pc, seconds_ago: i64, seconds: i64, state: State) -> Span {
        let start = pc.now - Duration::seconds(seconds_ago);
        Span { start, end: start + Duration::seconds(seconds), state }
    }

    #[test]
    fn phone_distractions_count_in_a_session_even_when_they_arrive_late() {
        let mut pc = Pc::new();
        pc.engine.db.add_device("phone", "Pixel", "hash").unwrap();
        let on_phone = |pc: &Pc, ago: i64, seconds: i64| {
            let start = pc.now - Duration::seconds(ago);
            let record = PhoneUse {
                package: "com.instagram.android".into(),
                label: "Instagram".into(),
                started_ms: time::epoch_ms(start),
                seconds,
                state: None,
            };
            pc.engine.db.save_phone_use("phone", &[(ago.to_string(), record)]).unwrap();
            pc.engine.phone_synced(start, start + Duration::seconds(seconds), pc.now).unwrap();
        };
        let id = pc.engine.start(SessionKind::Focus, Mode::Apps, 25, pc.now).unwrap().id;
        pc.using("code.exe", "", 400);
        on_phone(&pc, 200, 100);
        assert_eq!(pc.engine.live().score, Some(75));

        pc.using("code.exe", "", 200);
        pc.engine.end(pc.now).unwrap();
        on_phone(&pc, 100, 50);
        let score = |pc: &Pc| pc.engine.db.session(id).unwrap().unwrap().score;
        assert_eq!((score(&pc), pc.engine.live().finished.unwrap().score), (Some(75), Some(75)));

        // Another session has begun since, so this one is read back from storage.
        pc.engine.start(SessionKind::Focus, Mode::Apps, 25, pc.now).unwrap();
        pc.using("code.exe", "", 90);
        pc.engine.end(pc.now).unwrap();
        on_phone(&pc, 90 + 590, 150);
        assert!((49..=51).contains(&score(&pc).unwrap()), "{:?}", score(&pc));

        // Time outside a focus session is the user's own.
        let before = pc.engine.day(pc.now).unwrap().pc.score;
        pc.now += Duration::seconds(600);
        on_phone(&pc, 500, 400);
        assert_eq!(pc.engine.day(pc.now).unwrap().pc.score, before);
    }

    #[test]
    fn a_phone_does_not_count_when_only_conversation_is_judged() {
        let mut pc = Pc::new();
        pc.engine.db.add_device("phone", "Pixel", "hash").unwrap();
        let id = pc.engine.start(SessionKind::Focus, Mode::Voice, 25, pc.now).unwrap().id;
        pc.using("code.exe", "", 200);
        pc.engine.hear(id, talk(&pc, 180, 120, State::Focused)).unwrap();
        let start = pc.now - Duration::seconds(100);
        let record = PhoneUse {
            package: "com.instagram.android".into(),
            label: "Instagram".into(),
            started_ms: time::epoch_ms(start),
            seconds: 60,
            state: None,
        };
        pc.engine.db.save_phone_use("phone", &[("1".into(), record)]).unwrap();
        pc.engine.phone_synced(start, pc.now, pc.now).unwrap();
        assert_eq!(pc.engine.live().score, Some(100));
    }

    #[test]
    fn the_agent_looks_back_to_the_last_working_day() {
        // 4 May 2026 is a Monday, and 1 May the Friday before.
        let pc = Pc::new();
        let db = &pc.engine.db;
        db.insert("code.exe", "", "2026-05-01T10:00:00", 3000);
        db.insert("steam.exe", "", "2026-05-01T14:00:00", 600);
        db.insert("code.exe", "", "2026-05-04T07:00:00", 1800);
        db.insert("steam.exe", "", "2026-05-04T08:00:00", 1800);
        let report = |period| pc.engine.report(period, pc.now).unwrap();
        let today = report(Period::Today);
        assert_eq!((today.score, today.recorded_seconds), (Some(50), 3600));
        assert!(today.summary.contains("down from 83 on Friday"), "{}", today.summary);
        assert_eq!(today.tips[0].reason.matches("up from 10m on Friday").count(), 1, "{:?}", today.tips);
        let week = report(Period::Week);
        assert_eq!((week.score, week.recorded_seconds), (Some(67), 7200));
        assert!(week.tips[0].reason.starts_with("Steam took 40m in the last 7 days"), "{:?}", week.tips);
    }

    #[test]
    fn chit_chat_lowers_the_score_and_work_talk_does_not() {
        let mut pc = Pc::new();
        let id = pc.engine.start(SessionKind::Focus, Mode::Both, 25, pc.now).unwrap().id;
        assert_eq!(pc.engine.listens(), Some(id));
        pc.using("code.exe", "", 601);
        assert_eq!(pc.engine.live().score, Some(100));
        pc.engine.hear(id, talk(&pc, 300, 60, State::Focused)).unwrap();
        assert_eq!(pc.engine.live().score, Some(100));
        pc.engine.hear(id, talk(&pc, 200, 150, State::Distracted)).unwrap();
        let live = pc.engine.live();
        assert_eq!((live.score, live.distractions, live.last_talk), (Some(75), Some(1), Some(State::Distracted)));
        assert_eq!((live.talk.focused, live.talk.distracted), (60, 150));
        assert!(pc.engine.day(pc.now).unwrap().pc.score.unwrap() < 80);
    }

    #[test]
    fn voice_only_sessions_ignore_apps() {
        let mut pc = Pc::new();
        pc.using("code.exe", "", 60);
        let id = pc.engine.start(SessionKind::Focus, Mode::Voice, 25, pc.now).unwrap().id;
        let before = pc.engine.day(pc.now).unwrap().pc.totals;
        pc.using("steam.exe", "", 120);
        assert_eq!((pc.engine.live().score, pc.engine.live().app), (None, None));
        assert_eq!(pc.engine.day(pc.now).unwrap().pc.totals, before);
        pc.engine.hear(id, talk(&pc, 100, 90, State::Focused)).unwrap();
        assert_eq!(pc.engine.live().score, Some(100));
        pc.engine.end(pc.now).unwrap();
        pc.using("code.exe", "", 5);
        assert_eq!((pc.engine.live().status, pc.engine.listens()), (Status::Active, None));
    }

    #[test]
    fn the_last_words_count_after_the_end() {
        let mut pc = Pc::new();
        let id = pc.engine.start(SessionKind::Focus, Mode::Both, 25, pc.now).unwrap().id;
        pc.using("code.exe", "", 301);
        pc.engine.end(pc.now).unwrap();
        assert_eq!(pc.engine.live().finished.unwrap().score, Some(100));
        // Half of this falls after the end, so only half counts.
        pc.engine.hear(id, talk(&pc, 60, 120, State::Distracted)).unwrap();
        let finished = pc.engine.live().finished.unwrap();
        assert_eq!((finished.score, finished.distractions), (Some(80), Some(1)));
        pc.engine.hear(id + 1, talk(&pc, 60, 60, State::Distracted)).unwrap();
        assert_eq!(pc.engine.db.talk_since(pc.now - Duration::days(1)).unwrap().len(), 1);
    }

    #[test]
    fn a_session_without_its_microphone_is_undone() {
        let pc = Pc::new();
        let id = pc.engine.start(SessionKind::Focus, Mode::Voice, 25, pc.now).unwrap().id;
        pc.engine.discard(id).unwrap();
        assert!(pc.engine.live().session.is_none() && pc.engine.db.session(id).unwrap().is_none());
        assert!(pc.engine.start(SessionKind::Focus, Mode::Apps, 25, pc.now).is_ok());
    }

    #[test]
    fn a_correction_changes_the_past_and_the_present() {
        let mut pc = Pc::new();
        pc.using("gimp.exe", "", 60);
        assert_eq!(pc.engine.day(pc.now).unwrap().pc.totals.focused, 0);
        let target = pc.engine.live().target.unwrap();
        pc.engine.save_rule(target.kind, &target.pattern, Some(State::Focused)).unwrap();
        pc.using("gimp.exe", "", 1);
        assert_eq!(pc.engine.live().state, Some(State::Focused));
        assert!(pc.engine.day(pc.now).unwrap().pc.totals.focused >= 55);
    }

    #[test]
    fn deleting_history_clears_the_day_and_keeps_sessions() {
        let mut pc = Pc::new();
        pc.engine.start(SessionKind::Focus, Mode::Apps, 25, pc.now).unwrap();
        pc.using("code.exe", "", 60);
        pc.engine.end(pc.now).unwrap();
        pc.engine.delete_activity().unwrap();
        assert_eq!(pc.engine.day(pc.now).unwrap().pc.totals.total(), 0);
        assert_eq!(pc.engine.db.recent_sessions().unwrap().len(), 1);
    }
}
