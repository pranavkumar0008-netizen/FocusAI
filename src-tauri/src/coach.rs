//! Watches recent behaviour and decides when a suggestion would help.
//!
//! Suggestions are rare on purpose: each kind has a cooldown, and nothing is
//! ever started without the user choosing it.

use std::collections::{HashMap, VecDeque};

use chrono::{Duration, NaiveDateTime};
use serde::Serialize;
use ts_rs::TS;

use crate::classify::State;
use crate::history::{Patterns, Risk};

const SHOWN_MINUTES: i64 = 8;
const IGNORED_MINUTES: i64 = 20;
const DISMISSED_MINUTES: i64 = 45;
const ACCEPTED_MINUTES: i64 = 10;
/// Shorter stints are usually just passing through.
const REAL_DISTRACTION_SECONDS: i64 = 10;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, TS)]
#[serde(rename_all = "lowercase")]
#[ts(export)]
pub enum Advice {
    Focus,
    Break,
}

#[derive(Clone, Debug, PartialEq, Serialize, TS)]
#[ts(export)]
pub struct Suggestion {
    pub id: u32,
    pub advice: Advice,
    pub message: String,
    pub reason: String,
    /// Worth a Windows notification, because the user is probably elsewhere.
    #[serde(skip)]
    pub urgent: bool,
    #[serde(skip)]
    kind: Kind,
    #[serde(skip)]
    until: NaiveDateTime,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
enum Kind {
    Break,
    Reset,
    Focus,
}

struct Stint {
    app: String,
    state: State,
    start: NaiveDateTime,
    end: NaiveDateTime,
}

/// What the user is doing now, and how long they have been in this state.
pub struct Now<'a> {
    pub app: &'a str,
    pub state: State,
    pub idle: i64,
    pub at: NaiveDateTime,
}

#[derive(Default)]
pub struct Coach {
    stints: VecDeque<Stint>,
    state_since: Option<NaiveDateTime>,
    switches: i64,
    current: Option<Suggestion>,
    cooldown: HashMap<Kind, NaiveDateTime>,
    after_session: Option<NaiveDateTime>,
    last_id: u32,
}

impl Coach {
    /// Forget behaviour, for example when the user steps away.
    pub fn pause(&mut self) {
        self.state_since = None;
        self.switches = 0;
        if let Some(last) = self.stints.back() {
            // A new stint begins on return, even in the same app.
            let (app, state, end) = (String::new(), last.state, last.end);
            self.stints.push_back(Stint { app, state, start: end, end });
        }
    }

    pub fn reset(&mut self) {
        *self = Coach { last_id: self.last_id, ..Default::default() };
    }

    /// A finished session of 25 minutes or more earns a break suggestion.
    pub fn session_completed(&mut self, seconds: i64, now: NaiveDateTime) {
        if seconds >= 25 * 60 {
            self.after_session = Some(now + Duration::minutes(30));
        }
    }

    pub fn observe(&mut self, now: &Now) {
        let same_state = self.stints.back().is_some_and(|last| last.state == now.state);
        match self.stints.back_mut() {
            Some(last) if same_state && last.app == now.app => last.end = now.at,
            last => {
                if let Some(last) = last {
                    last.end = now.at;
                    if same_state && last.app != now.app {
                        self.switches += 1;
                    }
                }
                self.stints.push_back(Stint { app: now.app.into(), state: now.state, start: now.at, end: now.at });
            }
        }
        if !same_state || self.state_since.is_none() {
            self.state_since = Some(now.at);
            self.switches = 0;
        }
        let oldest = now.at - Duration::minutes(5);
        while self.stints.len() > 1 && (self.stints[0].end < oldest || self.stints.len() > 60) {
            self.stints.pop_front();
        }
    }

    fn seconds_in_state(&self, now: NaiveDateTime) -> i64 {
        self.state_since.map_or(0, |since| (now - since).num_seconds())
    }

    fn recent_switches(&self, now: NaiveDateTime, seconds: i64) -> usize {
        self.stints.iter().skip(1).filter(|stint| (now - stint.start).num_seconds() <= seconds).count()
    }

    /// Going back and forth between the same two apps, or simply very often.
    fn switching(&self, now: NaiveDateTime) -> bool {
        let recent: Vec<&Stint> = self.stints.iter().filter(|stint| (now - stint.start).num_seconds() <= 180).collect();
        let mut pairs: HashMap<(&str, &str), usize> = HashMap::new();
        for pair in recent.windows(2) {
            let (a, b) = (pair[0].app.as_str(), pair[1].app.as_str());
            *pairs.entry((a.min(b), a.max(b))).or_default() += 1;
        }
        self.recent_switches(now, 120) >= 8 || recent.len() > 4 && pairs.values().any(|count| *count >= 3)
    }

    fn left_focus(&self) -> bool {
        self.stints.iter().zip(self.stints.iter().skip(1)).any(|(from, to)| {
            from.state == State::Focused && to.state != State::Focused && (from.end - from.start).num_seconds() >= 3
        })
    }

    fn distractions(&self) -> usize {
        // Several distracting apps in a row are one distraction.
        let mut count = 0;
        let mut seconds = 0;
        for stint in &self.stints {
            if stint.state == State::Distracted {
                let before = seconds;
                seconds += (stint.end - stint.start).num_seconds();
                count += usize::from(before < REAL_DISTRACTION_SECONDS && seconds >= REAL_DISTRACTION_SECONDS);
            } else {
                seconds = 0;
            }
        }
        count
    }

    /// Whether this distraction is strong compared with the user's own past.
    fn intense(&self, now: &Now, usual: &Patterns) -> bool {
        let seconds = self.seconds_in_state(now.at);
        if seconds <= 0 {
            return false;
        }
        let length = if usual.typical_distraction > 0.0 {
            match seconds as f64 / usual.typical_distraction {
                ratio if ratio >= 4.0 => 40,
                ratio if ratio >= 2.0 => 30,
                ratio if ratio >= 1.5 => 18,
                ratio if ratio >= 1.2 => 8,
                _ => 0,
            }
        } else {
            match seconds {
                300.. => 30,
                120.. => 20,
                60.. => 10,
                _ => 0,
            }
        };
        let switching = if usual.switches_per_minute > 0.0 {
            match self.switches as f64 / (seconds as f64 / 60.0) / usual.switches_per_minute {
                ratio if ratio >= 3.0 => 30,
                ratio if ratio >= 2.0 => 20,
                ratio if ratio >= 1.5 => 10,
                _ => 0,
            }
        } else {
            match self.switches {
                10.. => 25,
                5.. => 15,
                _ => 0,
            }
        };
        let still = match now.idle as f64 / seconds as f64 {
            ratio if ratio >= 0.6 => 20,
            ratio if ratio >= 0.4 => 12,
            ratio if ratio >= 0.25 => 5,
            _ => 0,
        };
        length + switching + still >= 60
    }

    fn candidate(&self, now: Option<&Now>, usual: &Patterns, at: NaiveDateTime) -> Option<(Kind, String, String)> {
        if self.after_session.is_some_and(|until| at < until) {
            return Some((
                Kind::Break,
                "You finished a good stretch of focus. Time for a short break?".into(),
                "Your last focus session ran for 25 minutes or more.".into(),
            ));
        }
        let now = now?;
        match now.state {
            State::Focused if self.seconds_in_state(at) >= 3600 => Some((
                Kind::Break,
                "You have been focused for a long time. A short break may help.".into(),
                format!("About {} minutes without stopping.", self.seconds_in_state(at) / 60),
            )),
            State::Distracted if self.distractions() >= 2 && self.intense(now, usual) => Some((
                Kind::Reset,
                "It looks like focus is slipping. A five minute reset may help.".into(),
                format!(
                    "{} distractions in the last few minutes, and this one is longer or busier than usual for you.",
                    self.distractions()
                ),
            )),
            State::Distracted if self.switching(at) || self.left_focus() => {
                let outlook = usual.outlook(at, Some(now.state));
                (outlook.risk == Risk::Elevated).then(|| {
                    let reason = outlook.reasons.into_iter().next().unwrap_or(outlook.summary);
                    (Kind::Focus, "You often get distracted around now. Want to start a focus session?".into(), reason)
                })
            }
            _ => None,
        }
    }

    /// Update the suggestion. Returns it only when it has just appeared.
    pub fn advise(
        &mut self,
        now: Option<&Now>,
        usual: &Patterns,
        in_session: bool,
        at: NaiveDateTime,
    ) -> Option<Suggestion> {
        if in_session {
            self.current = None;
            self.after_session = None;
            return None;
        }
        if let Some(current) = &self.current {
            if at < current.until {
                return None;
            }
            self.cooldown.insert(current.kind, at + Duration::minutes(IGNORED_MINUTES));
            self.current = None;
        }
        let (kind, message, reason) = self.candidate(now, usual, at)?;
        if self.cooldown.get(&kind).is_some_and(|until| at < *until) {
            return None;
        }
        self.after_session = None;
        self.last_id += 1;
        let suggestion = Suggestion {
            id: self.last_id,
            advice: if kind == Kind::Focus { Advice::Focus } else { Advice::Break },
            message,
            reason,
            urgent: kind != Kind::Break,
            kind,
            until: at + Duration::minutes(SHOWN_MINUTES),
        };
        self.current = Some(suggestion.clone());
        Some(suggestion)
    }

    pub fn current(&self) -> Option<&Suggestion> {
        self.current.as_ref()
    }

    /// Clear a suggestion the user answered. Returns false if it was already gone.
    pub fn answer(&mut self, id: u32, accepted: bool, now: NaiveDateTime) -> bool {
        let Some(current) = self.current.take_if(|current| current.id == id) else { return false };
        let minutes = if accepted { ACCEPTED_MINUTES } else { DISMISSED_MINUTES };
        self.cooldown.insert(current.kind, now + Duration::minutes(minutes));
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::time;

    struct Scene {
        coach: Coach,
        at: NaiveDateTime,
    }

    impl Scene {
        fn new() -> Self {
            Scene { coach: Coach::default(), at: time::parse("2026-05-04T14:00:00").unwrap() }
        }

        fn spend(&mut self, app: &str, state: State, seconds: i64) -> Option<Suggestion> {
            let mut appeared = None;
            for _ in 0..seconds {
                self.at += Duration::seconds(1);
                let now = Now { app, state, idle: 0, at: self.at };
                self.coach.observe(&now);
                appeared = self.coach.advise(Some(&now), &Patterns::default(), false, self.at).or(appeared);
            }
            appeared
        }
    }

    #[test]
    fn an_hour_of_focus_earns_one_break_suggestion() {
        let mut scene = Scene::new();
        assert!(scene.spend("code.exe", State::Focused, 3590).is_none());
        let first = scene.spend("code.exe", State::Focused, 60).unwrap();
        assert_eq!((first.advice, first.urgent), (Advice::Break, false));
        assert!(scene.coach.answer(first.id, false, scene.at));
        assert!(scene.spend("code.exe", State::Focused, 40 * 60).is_none(), "dismissed for 45 minutes");
        assert!(scene.spend("code.exe", State::Focused, 6 * 60).is_some());
    }

    #[test]
    fn ordinary_work_across_apps_is_left_alone() {
        let mut scene = Scene::new();
        for _ in 0..20 {
            assert!(scene.spend("code.exe", State::Focused, 20).is_none());
            assert!(scene.spend("explorer.exe", State::Neutral, 6).is_none());
        }
    }

    #[test]
    fn repeated_busy_distraction_suggests_a_reset() {
        let mut scene = Scene::new();
        scene.spend("steam.exe", State::Distracted, 30);
        scene.spend("code.exe", State::Focused, 5);
        let mut found = None;
        for round in 0..30 {
            let app = if round % 2 == 0 { "steam.exe" } else { "tiktok.exe" };
            found = found.or(scene.spend(app, State::Distracted, 5));
        }
        // No history: long (20) plus busy (25) is not enough without stillness.
        assert!(found.is_none());
        let now = Now { app: "steam.exe", state: State::Distracted, idle: 200, at: scene.at };
        scene.coach.observe(&now);
        let reset = scene.coach.advise(Some(&now), &Patterns::default(), false, scene.at).unwrap();
        assert_eq!((reset.advice, reset.urgent), (Advice::Break, true));
    }

    #[test]
    fn a_session_hides_suggestions_and_a_finished_one_offers_a_break() {
        let mut scene = Scene::new();
        scene.coach.session_completed(1500, scene.at);
        let shown = scene.coach.advise(None, &Patterns::default(), false, scene.at).unwrap();
        assert!(shown.message.contains("short break"));
        scene.coach.advise(None, &Patterns::default(), true, scene.at);
        assert!(scene.coach.current().is_none());
        assert!(!scene.coach.answer(shown.id, true, scene.at));
    }
}
