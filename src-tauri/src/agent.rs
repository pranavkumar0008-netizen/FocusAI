//! A separate agent that reads what was recorded about apps, conversations and
//! focus sessions, then says how it is going and how to be distracted less.
//!
//! Everything it says is worked out from the records by the rules below, so it
//! can always give its reason. A language model small enough for an ordinary PC
//! was tried here and made things up, such as breaks that never happened.

use serde::{Deserialize, Serialize};
use ts_rs::TS;

use crate::classify::State;
use crate::db::Session;
use crate::history::{PcDay, Split};

const MAX_TIPS: usize = 3;
/// Less recorded time than this is too little to say anything about.
const ENOUGH_SECONDS: i64 = 15 * 60;
/// Advice must be about at least this much time, and a twentieth of the total.
const MIN_SECONDS: i64 = 5 * 60;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize, TS)]
#[serde(rename_all = "lowercase")]
#[ts(export)]
pub enum Period {
    Today,
    Week,
}

impl Period {
    fn when(self) -> &'static str {
        match self {
            Period::Today => "today",
            Period::Week => "in the last 7 days",
        }
    }
}

/// Everything the agent looks at. It never sees window titles or words.
#[derive(Clone, Debug, Default)]
pub struct Records {
    pub pc: PcDay,
    /// By hour of the day, from 0 to 23.
    pub hours: Vec<Split>,
    /// Focus sessions that have ended.
    pub sessions: Vec<Session>,
    /// Phone use while a focus session was running.
    pub phone_seconds: i64,
}

/// An earlier time to compare with, and what to call it, such as "yesterday".
#[derive(Clone, Debug)]
pub struct Earlier {
    pub name: String,
    pub pc: PcDay,
}

#[derive(Clone, Debug, PartialEq, Serialize, TS)]
#[ts(export)]
pub struct Tip {
    pub action: String,
    pub reason: String,
}

#[derive(Clone, Debug, PartialEq, Serialize, TS)]
#[ts(export)]
pub struct Report {
    #[ts(type = "number | null")]
    pub score: Option<i64>,
    /// Empty when there is too little to go on.
    pub summary: String,
    /// The advice worth most time comes first.
    pub tips: Vec<Tip>,
    /// What the report is based on.
    #[ts(type = "number")]
    pub recorded_seconds: i64,
    #[ts(type = "number")]
    pub talk_seconds: i64,
    #[ts(type = "number")]
    pub sessions: i64,
}

fn name_of(app: &str) -> String {
    let name = app.strip_suffix(".exe").or_else(|| app.strip_suffix(".EXE")).unwrap_or(app);
    let known = match name.to_lowercase().as_str() {
        "steamwebhelper" => "Steam",
        "epicgameslauncher" => "Epic Games",
        "robloxplayerbeta" => "Roblox",
        "youtube" => "YouTube",
        "tiktok" => "TikTok",
        "linkedin" => "LinkedIn",
        "whatsapp" => "WhatsApp",
        _ => {
            let mut letters = name.chars();
            return letters.next().map_or("One app".into(), |first| first.to_uppercase().chain(letters).collect());
        }
    };
    known.into()
}

/// The same short style as the window, such as 44m or 1h 25m.
fn duration(seconds: i64) -> String {
    match (seconds / 3600, seconds % 3600 / 60) {
        (0, minutes) => format!("{minutes}m"),
        (hours, 0) => format!("{hours}h"),
        (hours, minutes) => format!("{hours}h {minutes}m"),
    }
}

fn clock(hour: usize) -> String {
    let half = if hour % 24 < 12 { "am" } else { "pm" };
    format!("{} {half}", (hour + 11) % 12 + 1)
}

fn distracting_apps(pc: &PcDay) -> impl Iterator<Item = (String, i64)> {
    pc.apps.iter().filter(|app| app.state == State::Distracted).map(|app| (name_of(&app.name), app.seconds))
}

/// " That is up from 20m yesterday.", when the change is worth mentioning.
fn change(now: i64, before: i64, period: Period, earlier: &str) -> String {
    let much = |more: i64, less: i64| less >= 60 && more - less >= MIN_SECONDS && more * 4 >= less * 5;
    if much(now, before) {
        format!(" That is up from {} {earlier}.", duration(before))
    } else if period == Period::Week && much(before, now) {
        // Today isn't over, so less than on an earlier day proves nothing yet.
        format!(" That is down from {} {earlier}, so keep going.", duration(before))
    } else {
        String::new()
    }
}

fn summary(period: Period, records: &Records, earlier: Option<&Earlier>) -> String {
    let (pc, when) = (&records.pc, period.when());
    let score = pc.score.unwrap_or_default();
    let compared = earlier.and_then(|earlier| Some((score - earlier.pc.score?, earlier.pc.score?, &earlier.name)));
    let mut text = match (score, period) {
        (70.., Period::Today) => "You are on track today".to_string(),
        (70.., Period::Week) => "You have been on track in the last 7 days".into(),
        (40..=69, Period::Today) => "You are drifting today".into(),
        (40..=69, Period::Week) => "You have been drifting in the last 7 days".into(),
        _ => format!("You have been distracted for much of the time {when}"),
    };
    text += &format!(", with a focus score of {score}");
    text += &match compared {
        Some((5.., before, name)) => format!(", up from {before} {name}."),
        Some((..=-5, before, name)) => format!(", down from {before} {name}."),
        Some((_, before, name)) => format!(", much like the {before} {name}."),
        None => ".".into(),
    };

    let lost = pc.totals.distracted;
    let app = distracting_apps(pc).next().filter(|(_, seconds)| *seconds >= 60);
    let chat = pc.talk.distracted;
    let worst = match app {
        Some((name, seconds)) if seconds >= chat => Some((name, seconds)),
        _ => (chat >= 60).then_some(("chit-chat".to_string(), chat)),
    };
    text += &format!(" {} went to focus", duration(pc.totals.focused));
    text += &match worst {
        _ if lost < 60 => " and almost nothing was lost to distractions.".to_string(),
        Some((name, seconds)) if seconds * 2 >= lost => {
            format!(" and {} was lost to distractions, mostly {name}.", duration(lost))
        }
        Some((name, seconds)) => {
            format!(
                " and {} was lost to distractions. The biggest was {name}, at {}.",
                duration(lost),
                duration(seconds)
            )
        }
        None => format!(" and {} was lost to distractions.", duration(lost)),
    };

    if pc.talk.focused + pc.talk.distracted >= 60 {
        text += &format!(
            " In the conversations it heard, {} was about work and {} was chit-chat.",
            duration(pc.talk.focused),
            duration(pc.talk.distracted)
        );
    }
    let finished = records.sessions.iter().filter(|session| session.completed).count();
    match records.sessions.len() {
        0 => {}
        1 if finished == 1 => text += " You finished the one focus session you started.",
        1 => text += " You started one focus session and stopped it early.",
        count => text += &format!(" You finished {finished} of {count} focus sessions."),
    }
    text
}

/// Advice that the records support, with the most time at stake first.
fn tips(period: Period, records: &Records, earlier: Option<&Earlier>) -> Vec<Tip> {
    let (pc, when) = (&records.pc, period.when());
    let least = MIN_SECONDS.max(pc.totals.total() / 20);
    let versus = |now: i64, of: &dyn Fn(&PcDay) -> i64| {
        earlier.map_or(String::new(), |earlier| change(now, of(&earlier.pc), period, &earlier.name))
    };
    let mut found: Vec<(i64, Tip)> = Vec::new();
    let mut add = |stake: i64, action: String, reason: String| found.push((stake, Tip { action, reason }));

    let mut apps = distracting_apps(pc).filter(|(_, seconds)| *seconds >= least);
    if let Some((name, seconds)) = apps.next() {
        let before =
            |pc: &PcDay| distracting_apps(pc).find(|(other, _)| *other == name).map_or(0, |(_, seconds)| seconds);
        add(
            seconds,
            format!("Close {name} while you work, and keep it for your breaks."),
            format!(
                "{name} took {} {when}, more than any other distraction on screen.{}",
                duration(seconds),
                versus(seconds, &before)
            ),
        );
    }

    let chat = pc.talk.distracted;
    if chat >= least {
        add(
            chat,
            "Save the chat for a shared break, and say so kindly when someone stops by.".into(),
            format!("Chit-chat took {} {when}.{}", duration(chat), versus(chat, &|pc| pc.talk.distracted)),
        );
    }

    if let Some((hour, split)) = records.hours.iter().enumerate().max_by_key(|(_, split)| split.distracted)
        && split.distracted >= least.max(600)
        // An hour only stands out if the distraction isn't spread evenly.
        && split.distracted * 4 >= pc.totals.distracted
    {
        add(
            split.distracted * 9 / 10,
            match period {
                Period::Today => {
                    format!("Start a focus session at {} tomorrow, before the distractions begin.", clock(hour))
                }
                Period::Week => {
                    format!("Start a focus session at {} each day, before the distractions begin.", clock(hour))
                }
            },
            format!(
                "{} was lost between {} and {} {when}, more than in any other hour.",
                duration(split.distracted),
                clock(hour),
                clock(hour + 1)
            ),
        );
    }

    let visits = pc.segments.iter().filter(|part| part.state == State::Distracted && part.end - part.start >= 1.0);
    let visits = visits.count();
    let often = if period == Period::Today { 5 } else { 20 };
    if visits >= often && pc.totals.distracted >= least {
        add(
            pc.totals.distracted / 2,
            "Turn off notifications, and check messages at two set times instead.".into(),
            format!(
                "You left your work for a minute or more {visits} times {when}, about {} each time.",
                duration((pc.totals.distracted / visits as i64).max(60))
            ),
        );
    }

    if records.phone_seconds >= 120 {
        add(
            records.phone_seconds * 2,
            "Put your phone in a drawer before you start a focus session.".into(),
            format!("It was used for {} while focus sessions were running {when}.", duration(records.phone_seconds)),
        );
    }

    let early: Vec<&Session> = records.sessions.iter().filter(|session| !session.completed).collect();
    if early.len() >= 2 && early.len() * 2 >= records.sessions.len() {
        let usual = early.iter().map(|session| session.actual_seconds).sum::<i64>() / early.len() as i64;
        add(
            900,
            "Pick a shorter focus session, and finish it.".into(),
            format!(
                "{} of {} focus sessions were stopped early {when}, after about {}.",
                early.len(),
                records.sessions.len(),
                duration(usual.max(60))
            ),
        );
    }

    if pc.totals.neutral * 5 >= pc.totals.total() * 2 {
        add(
            pc.totals.neutral / 3,
            "Sort the apps you use most in Apps & sites.".into(),
            format!(
                "{} {when} went to apps that count as neither work nor distraction. Sorting them makes the score fair.",
                duration(pc.totals.neutral)
            ),
        );
    }

    if let Some((hour, split)) = records.hours.iter().enumerate().max_by_key(|(_, split)| split.focused)
        && split.focused >= 1200
    {
        add(
            2,
            format!("Keep {} free for your hardest task.", clock(hour)),
            format!("It was your best hour {when}, with {} of focus.", duration(split.focused)),
        );
    }
    if records.sessions.is_empty() {
        add(
            1,
            "Run a focus session for your next important task.".into(),
            format!("None has been finished {when}. A session gives one task a score of its own."),
        );
    }
    found.sort_by_key(|(stake, _)| -stake);
    found.into_iter().take(MAX_TIPS).map(|(_, tip)| tip).collect()
}

pub fn enough(pc: &PcDay) -> bool {
    pc.totals.total() >= ENOUGH_SECONDS
}

pub fn report(period: Period, records: &Records, earlier: Option<&Earlier>) -> Report {
    let ready = enough(&records.pc);
    Report {
        score: records.pc.score,
        summary: if ready { summary(period, records, earlier) } else { String::new() },
        tips: if ready { tips(period, records, earlier) } else { Vec::new() },
        recorded_seconds: records.pc.totals.total(),
        talk_seconds: records.pc.talk.total(),
        sessions: records.sessions.len() as i64,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::db::{Mode, SessionKind};
    use crate::history::{AppTime, Segment};
    use crate::time;

    fn split([focused, neutral, distracted]: [i64; 3]) -> Split {
        Split { focused: focused * 60, neutral: neutral * 60, distracted: distracted * 60 }
    }

    /// Records given in minutes. Distraction peaks at 2 pm and focus at 10 am.
    fn records(totals: [i64; 3], talk: [i64; 2], apps: &[(&str, State, i64)], visits: usize) -> Records {
        let mut hours = vec![Split::default(); 24];
        hours[10] = split([totals[0].min(52), 0, 0]);
        hours[14] = split([0, 0, totals[2].min(38)]);
        let app = |(name, state, minutes): &(&str, State, i64)| AppTime {
            name: name.to_string(),
            state: *state,
            seconds: minutes * 60,
        };
        let visit =
            |index| Segment { state: State::Distracted, start: index as f64 * 9.0, end: index as f64 * 9.0 + 4.0 };
        let pc = PcDay {
            totals: split(totals),
            score: split(totals).score(),
            talk: split([talk[0], 0, talk[1]]),
            segments: (0..visits).map(visit).collect(),
            apps: apps.iter().map(app).collect(),
            ..Default::default()
        };
        Records { pc, hours, ..Default::default() }
    }

    fn session(completed: bool) -> Session {
        let at = time::parse("2026-05-04T09:00:00").unwrap();
        Session {
            id: 1,
            kind: SessionKind::Focus,
            mode: Mode::Both,
            started_at: at,
            ends_at: at,
            planned_seconds: 1500,
            actual_seconds: if completed { 1500 } else { 420 },
            completed,
            coverage: None,
            distractions: None,
            switches: None,
            score: None,
        }
    }

    fn drifting() -> Records {
        let apps = [
            ("code.exe", State::Focused, 118),
            ("youtube", State::Distracted, 44),
            ("instagram", State::Distracted, 19),
        ];
        records([130, 40, 85], [12, 22], &apps, 9)
    }

    fn yesterday(records: Records) -> Option<Earlier> {
        Some(Earlier { name: "yesterday".into(), pc: records.pc })
    }

    #[test]
    fn a_drifting_day_is_explained() {
        let before = records([200, 20, 40], [0, 0], &[("youtube", State::Distracted, 20)], 3);
        let records = Records { sessions: vec![session(true), session(false)], ..drifting() };
        let report = report(Period::Today, &records, yesterday(before).as_ref());
        assert_eq!(
            report.summary,
            "You are drifting today, with a focus score of 59, down from 81 yesterday. 2h 10m went to focus and \
             1h 25m was lost to distractions, mostly YouTube. In the conversations it heard, 12m was about work and \
             22m was chit-chat. You finished 1 of 2 focus sessions."
        );
        assert_eq!(report.tips.len(), 3);
        assert_eq!(report.tips[0].action, "Close YouTube while you work, and keep it for your breaks.");
        assert_eq!(
            report.tips[0].reason,
            "YouTube took 44m today, more than any other distraction on screen. That is up from 20m yesterday."
        );
        assert_eq!(report.tips[1].reason, "You left your work for a minute or more 9 times today, about 9m each time.");
        assert_eq!(report.tips[2].reason, "38m was lost between 2 pm and 3 pm today, more than in any other hour.");
    }

    #[test]
    fn chit_chat_leads_when_it_cost_the_most() {
        let records = records([60, 0, 50], [5, 48], &[("reddit", State::Distracted, 2)], 2);
        let report = report(Period::Today, &records, None);
        assert!(report.summary.contains("50m was lost to distractions, mostly chit-chat."), "{}", report.summary);
        assert_eq!(report.tips[0].reason, "Chit-chat took 48m today.");
    }

    #[test]
    fn a_good_day_is_not_picked_apart() {
        let apps = [("winword.exe", State::Focused, 260), ("reddit", State::Distracted, 8)];
        let report = report(Period::Today, &records([260, 30, 14], [35, 6], &apps, 2), None);
        assert!(report.summary.starts_with("You are on track today, with a focus score of 90."));
        let actions: Vec<_> = report.tips.iter().map(|tip| tip.action.as_str()).collect();
        assert_eq!(
            actions,
            ["Keep 10 am free for your hardest task.", "Run a focus session for your next important task."]
        );
    }

    #[test]
    fn progress_over_a_week_is_noticed() {
        let before = records([100, 0, 200], [0, 0], &[("youtube", State::Distracted, 190)], 30);
        let report = report(Period::Week, &drifting(), yesterday(before).as_ref());
        assert!(report.tips[0].reason.ends_with("That is down from 3h 10m yesterday, so keep going."));
        assert!(report.summary.contains("up from 33"));
    }

    #[test]
    fn habits_around_sessions_and_unsorted_apps_get_advice() {
        let records = Records {
            sessions: vec![session(false), session(false), session(true)],
            phone_seconds: 600,
            ..records([20, 190, 2], [0, 0], &[("sap.exe", State::Neutral, 150)], 0)
        };
        let reasons: Vec<_> = tips(Period::Today, &records, None).into_iter().map(|tip| tip.reason).collect();
        assert!(reasons[0].starts_with("3h 10m today went to apps that count as neither"), "{reasons:?}");
        assert_eq!(reasons[1], "It was used for 10m while focus sessions were running today.");
        assert_eq!(reasons[2], "2 of 3 focus sessions were stopped early today, after about 7m.");
    }

    #[test]
    fn nothing_is_said_without_enough_to_go_on() {
        let report = report(Period::Today, &records([10, 0, 4], [0, 0], &[], 0), None);
        assert!(report.summary.is_empty() && report.tips.is_empty());
        assert_eq!(report.recorded_seconds, 14 * 60);
    }

    #[test]
    fn hours_read_like_a_clock() {
        assert_eq!([0, 9, 12, 13, 23, 24].map(clock), ["12 am", "9 am", "12 pm", "1 pm", "11 pm", "12 am"]);
    }
}
