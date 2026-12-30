//! Turns recorded activity into the day, the week, and personal patterns.
//!
//! Every number here is counted from the user's own records. A pattern is only
//! reported once there are enough examples of it.

use std::collections::{BTreeMap, BTreeSet, HashMap};

use chrono::{Datelike, Duration, NaiveDate, NaiveDateTime, NaiveTime, Timelike};
use serde::Serialize;
use ts_rs::TS;

use crate::classify::{self, RuleKind, Rules, State, Target};
use crate::db::{Activity, PhoneUse};
use crate::time;

/// A longer gap means the user stopped, so what follows is a new stretch.
const RUN_GAP_SECONDS: i64 = 60;
const MIN_EXAMPLES: usize = 3;
const WEEK_DAYS: i64 = 7;
pub const HEATMAP_DAYS: i64 = 28;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, TS)]
#[ts(export)]
pub struct Split {
    #[ts(type = "number")]
    pub focused: i64,
    #[ts(type = "number")]
    pub neutral: i64,
    #[ts(type = "number")]
    pub distracted: i64,
}

impl Split {
    fn add(&mut self, state: State, seconds: i64) {
        match state {
            State::Focused => self.focused += seconds,
            State::Neutral => self.neutral += seconds,
            State::Distracted => self.distracted += seconds,
        }
    }

    pub fn total(&self) -> i64 {
        self.focused + self.neutral + self.distracted
    }

    /// The focus score, from 0 to 100: the share of time spent on focus, with
    /// neutral time counting half. There is none in the first minute.
    pub fn score(&self) -> Option<i64> {
        let total = self.total();
        (total >= 60).then(|| ((self.focused as f64 + self.neutral as f64 / 2.0) * 100.0 / total as f64).round() as i64)
    }

    fn main_state(&self) -> State {
        if self.focused >= self.distracted && self.focused >= self.neutral {
            State::Focused
        } else if self.distracted >= self.neutral {
            State::Distracted
        } else {
            State::Neutral
        }
    }
}

/// A stretch of time, and what it counts as.
#[derive(Clone, Debug, PartialEq)]
pub struct Span {
    pub start: NaiveDateTime,
    pub end: NaiveDateTime,
    pub state: State,
}

impl Span {
    pub fn seconds(&self) -> i64 {
        time::seconds(self.start, self.end)
    }

    fn cut(&self, from: NaiveDateTime, to: NaiveDateTime, state: State) -> Option<Span> {
        let (start, end) = (self.start.max(from), self.end.min(to));
        (start < end).then_some(Span { start, end, state })
    }
}

pub fn add_up(spans: &[Span]) -> Split {
    let mut total = Split::default();
    spans.iter().for_each(|span| total.add(span.state, span.seconds()));
    total
}

/// What each moment counts as once conversations are included. Chit-chat or a
/// distracting app makes it distracted; otherwise work in either is focus. Talk
/// away from the screen counts by itself. Unclear talk changes nothing.
///
/// Both lists are in order of time, and conversations never overlap.
pub fn judged(apps: &[Span], talk: &[Span]) -> Vec<Span> {
    let talk: Vec<&Span> = talk.iter().filter(|item| item.state != State::Neutral).collect();
    let mut result = Vec::with_capacity(apps.len() + talk.len());
    let mut first = 0;
    for app in apps {
        while talk.get(first).is_some_and(|item| item.end <= app.start) {
            first += 1;
        }
        let mut at = app.start;
        for item in talk[first..].iter().take_while(|item| item.start < app.end) {
            let both = [app.state, item.state];
            let state = if both.contains(&State::Distracted) { State::Distracted } else { State::Focused };
            result.extend(app.cut(at, item.start, app.state));
            result.extend(app.cut(item.start, item.end, state));
            at = item.end;
        }
        result.extend(app.cut(at, app.end, app.state));
    }
    let mut first = 0;
    for item in talk {
        while apps.get(first).is_some_and(|app| app.end <= item.start) {
            first += 1;
        }
        let mut at = item.start;
        for app in apps[first..].iter().take_while(|app| app.start < item.end) {
            result.extend(item.cut(at, app.start, item.state));
            at = at.max(app.end);
        }
        result.extend(item.cut(at, item.end, item.state));
    }
    result.sort_by_key(|span| span.start);
    result
}

/// Apps and conversations with phone use laid over them. The phone
/// alone says too little for a score, so it only counts beside something else.
pub fn combined(apps: &[Span], talk: &[Span], phone: &[Span]) -> Vec<Span> {
    let spans = judged(apps, talk);
    if spans.is_empty() || phone.is_empty() { spans } else { judged(&spans, phone) }
}

/// Work and distractions on a phone while a focus session was running.
pub fn phone_spans(
    records: &[PhoneUse],
    focus: &[(NaiveDateTime, NaiveDateTime)],
    rules: &Rules,
    now: NaiveDateTime,
) -> Vec<Span> {
    let all = used(records, rules);
    // Two phones used at once still count once.
    let only = |state| {
        let mut merged: Vec<Span> = Vec::new();
        for span in all.iter().filter(|span| span.state == state) {
            for span in focus.iter().filter_map(|(from, to)| span.cut(*from, (*to).min(now), state)) {
                match merged.last_mut() {
                    Some(last) if span.start <= last.end => last.end = last.end.max(span.end),
                    _ => merged.push(span),
                }
            }
        }
        merged
    };
    judged(&only(State::Focused), &only(State::Distracted))
}

/// When a phone was used, in order, and what each stretch counts as.
fn used(records: &[PhoneUse], rules: &Rules) -> Vec<Span> {
    let span = |item: &PhoneUse| {
        let start = time::from_epoch_ms(item.started_ms)?;
        let state = rules.classify_phone(&item.package, &item.label, item.state);
        Some(Span { start, end: start + Duration::seconds(item.seconds), state })
    };
    let mut spans: Vec<Span> = records.iter().filter_map(span).collect();
    spans.sort_by_key(|span| span.start);
    spans
}

/// How long two lists of spans, each in order, ran at the same time.
fn overlap(one: &[Span], other: &[Span]) -> i64 {
    let shared =
        |a: &Span| other.iter().filter_map(|b| a.cut(b.start, b.end, a.state)).map(|span| span.seconds()).sum::<i64>();
    one.iter().map(shared).sum()
}

/// Everything recorded over some time that counts towards a score.
#[derive(Clone, Debug, Default)]
pub struct Recorded {
    pub activity: Vec<Activity>,
    pub talk: Vec<Span>,
    /// Only work and distractions during focus sessions, from `phone_spans`.
    pub phone: Vec<Span>,
}

impl Recorded {
    fn spans(&self, rules: &Rules, from: NaiveDateTime, to: NaiveDateTime) -> Vec<Span> {
        let apps = within(&app_spans(&self.activity, rules), from, to);
        combined(&apps, &within(&self.talk, from, to), &within(&self.phone, from, to))
    }
}

pub fn app_spans(records: &[Activity], rules: &Rules) -> Vec<Span> {
    records
        .iter()
        .map(|item| Span {
            start: item.start,
            end: item.start + Duration::seconds(item.seconds),
            state: rules.classify(&item.process, &item.title),
        })
        .collect()
}

/// A stretch of one kind, in minutes since midnight.
#[derive(Clone, Debug, PartialEq, Serialize, TS)]
#[ts(export)]
pub struct Segment {
    pub state: State,
    pub start: f64,
    pub end: f64,
}

#[derive(Clone, Debug, PartialEq, Serialize, TS)]
#[ts(export)]
pub struct AppTime {
    /// A program such as `code.exe`, a distracting site, or an app on a phone.
    pub name: String,
    pub state: State,
    #[ts(type = "number")]
    pub seconds: i64,
}

#[derive(Clone, Debug, Default, Serialize, TS)]
#[ts(export)]
pub struct PcDay {
    /// Apps and conversations together.
    pub totals: Split,
    #[ts(type = "number | null")]
    pub score: Option<i64>,
    /// Conversations alone: about work, unclear, and chit-chat.
    pub talk: Split,
    pub segments: Vec<Segment>,
    /// Distracting phone use during focus sessions, in seconds.
    #[ts(type = "number")]
    pub phone: i64,
    pub apps: Vec<AppTime>,
    #[ts(type = "number")]
    pub longest_focus: i64,
}

#[derive(Clone, Debug, PartialEq, Serialize, TS)]
#[ts(export)]
pub struct PhoneApp {
    pub package: String,
    pub name: String,
    pub state: State,
    #[ts(type = "number")]
    pub seconds: i64,
}

/// One stretch in one phone app.
#[derive(Clone, Debug, PartialEq, Serialize, TS)]
#[ts(export)]
pub struct Visit {
    pub name: String,
    pub state: State,
    pub start: NaiveDateTime,
    #[ts(type = "number")]
    pub seconds: i64,
}

#[derive(Clone, Debug, Default, Serialize, TS)]
#[ts(export)]
pub struct PhoneDay {
    pub totals: Split,
    /// The phone's own focus score. It is separate from the PC's.
    #[ts(type = "number | null")]
    pub score: Option<i64>,
    pub segments: Vec<Segment>,
    pub apps: Vec<PhoneApp>,
    /// The latest stretches, newest first.
    pub visits: Vec<Visit>,
    /// Phone use while the PC was in use as well.
    #[ts(type = "number")]
    pub beside_pc: i64,
    /// Phone use while a focus session was running.
    #[ts(type = "number")]
    pub focus_seconds: i64,
    #[ts(type = "number")]
    pub focus_opens: i64,
    #[ts(type = "number")]
    pub focus_sessions: i64,
}

#[derive(Clone, Debug, Serialize, TS)]
#[ts(export)]
pub struct WeekDay {
    pub date: String,
    pub totals: Split,
    #[ts(type = "number | null")]
    pub score: Option<i64>,
}

#[derive(Clone, Debug, Serialize, TS)]
#[ts(export)]
pub struct Trends {
    pub week: Vec<WeekDay>,
    /// Seconds of focus. Rows are Monday to Sunday, columns are hours 0 to 23.
    #[ts(type = "number[][]")]
    pub heatmap: Vec<Vec<i64>>,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, TS)]
#[ts(export)]
pub struct Averages {
    #[ts(type = "number | null")]
    pub focus: Option<i64>,
    #[ts(type = "number | null")]
    pub distraction: Option<i64>,
    #[ts(type = "number | null")]
    pub refocus: Option<i64>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, TS)]
#[serde(rename_all = "lowercase")]
#[ts(export)]
pub enum Risk {
    Unknown,
    Low,
    Moderate,
    Elevated,
}

#[derive(Clone, Debug, Serialize, TS)]
#[ts(export)]
pub struct Outlook {
    pub risk: Risk,
    pub summary: String,
    pub reasons: Vec<String>,
}

fn tenth(minutes: f64) -> f64 {
    (minutes * 10.0).round() / 10.0
}

/// Join neighbouring stretches of one kind so a day reads clearly.
fn merge(mut segments: Vec<Segment>) -> Vec<Segment> {
    segments.sort_by(|a, b| a.start.total_cmp(&b.start));
    let mut merged: Vec<Segment> = Vec::new();
    for segment in segments {
        match merged.last_mut() {
            Some(last) if last.state == segment.state && segment.start - last.end <= 2.0 => {
                last.end = last.end.max(segment.end);
            }
            _ => merged.push(segment),
        }
    }
    merged
}

fn ranked(apps: HashMap<(String, State), AppTime>, count: usize) -> Vec<AppTime> {
    let mut apps: Vec<_> = apps.into_values().collect();
    apps.sort_by(|a, b| b.seconds.cmp(&a.seconds).then_with(|| a.name.cmp(&b.name)));
    apps.truncate(count);
    apps
}

pub fn within(spans: &[Span], from: NaiveDateTime, to: NaiveDateTime) -> Vec<Span> {
    spans.iter().filter_map(|span| span.cut(from, to, span.state)).collect()
}

pub fn pc_day(recorded: &Recorded, rules: &Rules, now: NaiveDateTime) -> PcDay {
    pc_time(recorded, rules, time::midnight(now), now)
}

/// Like a day, for any stretch of time. Segments count minutes from its start.
pub fn pc_time(recorded: &Recorded, rules: &Rules, from: NaiveDateTime, to: NaiveDateTime) -> PcDay {
    let spans = recorded.spans(rules, from, to);
    let talk = add_up(&within(&recorded.talk, from, to));
    let phone = if spans.is_empty() { 0 } else { add_up(&within(&recorded.phone, from, to)).distracted };
    let totals = add_up(&spans);
    let mut day = PcDay { totals, score: totals.score(), talk, phone, ..Default::default() };
    let minute = |at: NaiveDateTime| tenth((at - from).num_seconds() as f64 / 60.0);
    let segments =
        spans.iter().map(|span| Segment { state: span.state, start: minute(span.start), end: minute(span.end) });
    day.segments = merge(segments.collect());
    let mut apps = HashMap::new();
    for item in &recorded.activity {
        let begin = item.start.max(from);
        let end = (item.start + Duration::seconds(item.seconds)).min(to);
        let used = (end - begin).num_seconds();
        if used <= 0 {
            continue;
        }
        let state = rules.classify(&item.process, &item.title);
        // "YouTube" explains a distraction better than "Chrome" does.
        let name = match classify::target(&item.process, &item.title) {
            Some(Target { kind: RuleKind::Site, pattern }) if state == State::Distracted => pattern,
            _ => item.process.clone(),
        };
        apps.entry((name.to_lowercase(), state)).or_insert_with(|| AppTime { name, state, seconds: 0 }).seconds += used;
    }
    day.apps = ranked(apps, 12);
    day.longest_focus = day
        .segments
        .iter()
        .filter(|item| item.state == State::Focused)
        .map(|item| ((item.end - item.start) * 60.0).round() as i64)
        .max()
        .unwrap_or(0);
    day
}

/// One phone's day. `pc` is what the PC recorded, to tell when both were in use.
pub fn phone_day(
    records: &[PhoneUse],
    focus: &[(NaiveDateTime, NaiveDateTime)],
    pc: &[Activity],
    rules: &Rules,
    now: NaiveDateTime,
) -> PhoneDay {
    let midnight = time::midnight(now);
    let tomorrow = midnight + Duration::days(1);
    let running = |(start, end): &(NaiveDateTime, NaiveDateTime)| Span {
        start: *start,
        end: (*end).min(now),
        state: State::Focused,
    };
    let focus: Vec<Span> = focus.iter().map(running).collect();
    let mut day = PhoneDay { focus_sessions: focus.len() as i64, ..Default::default() };
    let minute = |at: NaiveDateTime| tenth((at - midnight).num_milliseconds() as f64 / 60_000.0);
    let (mut spans, mut segments) = (Vec::new(), Vec::new());
    let mut apps: HashMap<&str, PhoneApp> = HashMap::new();
    for item in records {
        let span =
            used(std::slice::from_ref(item), rules).pop().and_then(|span| span.cut(midnight, tomorrow, span.state));
        let Some(span) = span.filter(|span| span.seconds() > 0) else { continue };
        let (state, seconds) = (span.state, span.seconds());
        segments.push(Segment { state, start: minute(span.start), end: minute(span.end) });
        day.totals.add(state, seconds);
        let app = PhoneApp { package: item.package.clone(), name: item.label.clone(), state, seconds: 0 };
        apps.entry(&item.package).or_insert(app).seconds += seconds;
        let during = overlap(std::slice::from_ref(&span), &focus);
        day.focus_opens += i64::from(during > 0);
        day.focus_seconds += during;
        match day.visits.last_mut() {
            // Glancing at the home screen doesn't make it a new visit.
            Some(last) if last.name == item.label && time::seconds(last.start, span.start) <= last.seconds + 30 => {
                last.seconds = time::seconds(last.start, span.end).max(last.seconds);
            }
            _ => day.visits.push(Visit { name: item.label.clone(), state, start: span.start, seconds }),
        }
        spans.push(span);
    }
    day.beside_pc = overlap(&spans, &app_spans(pc, rules));
    day.score = day.totals.score();
    day.segments = merge(segments);
    day.visits.reverse();
    day.visits.truncate(20);
    day.apps = apps.into_values().collect();
    day.apps.sort_by(|a, b| b.seconds.cmp(&a.seconds).then_with(|| a.name.cmp(&b.name)));
    day.apps.truncate(12);
    day
}

/// Call `each` with the part of every span that falls in each clock hour.
fn by_hour(spans: &[Span], mut each: impl FnMut(NaiveDateTime, State, i64)) {
    for Span { start, end, state } in spans {
        let mut at = *start;
        while at < *end {
            let hour = at.date().and_hms_opt(at.hour(), 0, 0).unwrap_or(at) + Duration::hours(1);
            let stop = hour.min(*end);
            each(at, *state, (stop - at).num_seconds());
            at = stop;
        }
    }
}

/// Time by hour of the day, from 0 to 23, added up over every day.
pub fn hours(recorded: &Recorded, rules: &Rules, from: NaiveDateTime, to: NaiveDateTime) -> Vec<Split> {
    let mut hours = vec![Split::default(); 24];
    by_hour(&recorded.spans(rules, from, to), |at, state, seconds| hours[at.hour() as usize].add(state, seconds));
    hours
}

pub fn trends(recorded: &Recorded, rules: &Rules, now: NaiveDateTime) -> Trends {
    let today = now.date();
    let first = today - Duration::days(HEATMAP_DAYS - 1);
    let mut week: BTreeMap<NaiveDate, Split> =
        (0..WEEK_DAYS).map(|ago| (today - Duration::days(ago), Split::default())).collect();
    let mut heatmap = vec![vec![0; 24]; 7];
    by_hour(&recorded.spans(rules, first.and_time(NaiveTime::MIN), now), |at, state, used| {
        if let Some(day) = week.get_mut(&at.date()) {
            day.add(state, used);
        }
        if state == State::Focused && at.date() >= first {
            heatmap[at.weekday().num_days_from_monday() as usize][at.hour() as usize] += used;
        }
    });
    let week = week
        .into_iter()
        .map(|(date, totals)| WeekDay { date: date.to_string(), totals, score: totals.score() })
        .collect();
    Trends { week, heatmap }
}

/// Uninterrupted time in one state, possibly across several apps.
#[derive(Clone, Debug)]
pub struct Run {
    pub state: State,
    pub start: NaiveDateTime,
    pub end: NaiveDateTime,
    pub seconds: i64,
    pub apps: Vec<String>,
    switches: i64,
}

/// Group records into runs, removing any overlap so no second counts twice.
pub fn runs(records: &[Activity], rules: &Rules) -> Vec<Run> {
    let mut runs: Vec<Run> = Vec::new();
    let mut covered: Option<NaiveDateTime> = None;
    for item in records {
        let end = item.start + Duration::seconds(item.seconds);
        let start = covered.map_or(item.start, |covered| covered.max(item.start));
        covered = Some(covered.map_or(end, |covered| covered.max(end)));
        if end <= start {
            continue;
        }
        let state = rules.classify(&item.process, &item.title);
        let seconds = (end - start).num_seconds();
        match runs.last_mut() {
            Some(run) if run.state == state && (start - run.end).num_seconds() <= RUN_GAP_SECONDS => {
                if run.apps.last() != Some(&item.process) {
                    run.switches += 1;
                    run.apps.push(item.process.clone());
                }
                run.end = end;
                run.seconds += seconds;
            }
            _ => runs.push(Run { state, start, end, seconds, apps: vec![item.process.clone()], switches: 0 }),
        }
    }
    runs
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
enum PartOfDay {
    Morning,
    Afternoon,
    Evening,
    Night,
}

impl PartOfDay {
    fn at(time: NaiveDateTime) -> Self {
        match time.hour() {
            6..=11 => PartOfDay::Morning,
            12..=17 => PartOfDay::Afternoon,
            18..=21 => PartOfDay::Evening,
            _ => PartOfDay::Night,
        }
    }

    fn phrase(self) -> &'static str {
        match self {
            PartOfDay::Morning => "In the morning",
            PartOfDay::Afternoon => "In the afternoon",
            PartOfDay::Evening => "In the evening",
            PartOfDay::Night => "At night",
        }
    }
}

#[derive(Clone, Debug, Default)]
struct Exposure {
    seconds: i64,
    distractions: i64,
    days: BTreeSet<NaiveDate>,
    distraction_days: BTreeSet<NaiveDate>,
}

impl Exposure {
    /// Distractions per observed hour, so a rarely used hour isn't favoured.
    fn rate(&self) -> f64 {
        if self.seconds > 0 { self.distractions as f64 / (self.seconds as f64 / 3600.0) } else { 0.0 }
    }
}

#[derive(Clone, Debug, Default)]
struct Following {
    chances: i64,
    distractions: i64,
    days: BTreeSet<NaiveDate>,
    distraction_days: BTreeSet<NaiveDate>,
}

/// Personal patterns, worked out once and reused for a minute.
#[derive(Clone, Debug, Default)]
pub struct Patterns {
    pub averages: Averages,
    pub apps: Vec<AppTime>,
    /// Mean length of a distraction, for judging whether one is unusually long.
    pub typical_distraction: f64,
    pub switches_per_minute: f64,
    between_distractions: Option<(i64, usize)>,
    overall: Exposure,
    parts: BTreeMap<PartOfDay, Exposure>,
    after: HashMap<State, Following>,
}

fn mean(values: &[i64]) -> f64 {
    if values.is_empty() { 0.0 } else { values.iter().sum::<i64>() as f64 / values.len() as f64 }
}

fn reliable(values: &[i64]) -> Option<i64> {
    (values.len() >= MIN_EXAMPLES).then(|| mean(values).round() as i64)
}

pub fn patterns(records: &[Activity], rules: &Rules) -> Patterns {
    let runs = runs(records, rules);
    let lengths = |state| -> Vec<i64> { runs.iter().filter(|r| r.state == state).map(|r| r.seconds).collect() };
    let mut result = Patterns::default();

    let mut apps: HashMap<String, (String, Split)> = HashMap::new();
    for item in records {
        let entry = apps.entry(item.process.to_lowercase()).or_insert_with(|| (item.process.clone(), Split::default()));
        entry.1.add(rules.classify(&item.process, &item.title), item.seconds);
        if rules.classify(&item.process, &item.title) != State::Neutral {
            let part = result.parts.entry(PartOfDay::at(item.start)).or_default();
            for exposure in [&mut result.overall, part] {
                exposure.seconds += item.seconds;
                exposure.days.insert(item.start.date());
            }
        }
    }
    result.apps = apps
        .into_values()
        .map(|(name, split)| AppTime { name, state: split.main_state(), seconds: split.total() })
        .collect();
    result.apps.sort_by(|a, b| b.seconds.cmp(&a.seconds).then_with(|| a.name.cmp(&b.name)));
    result.apps.truncate(8);

    let mut refocus = Vec::new();
    let mut between = Vec::new();
    // Focus since the last distraction, and when that distraction ended, for as
    // long as the runs follow each other without a gap.
    let mut focus_since: Option<i64> = None;
    let mut distracted_until: Option<NaiveDateTime> = None;
    let mut previous: Option<&Run> = None;
    for run in &runs {
        let date = run.start.date();
        let follows = previous.filter(|last| (run.start - last.end).num_seconds() <= RUN_GAP_SECONDS);
        if follows.is_none() {
            focus_since = None;
            distracted_until = None;
        }
        if let Some(last) = follows {
            let following = result.after.entry(last.state).or_default();
            following.chances += 1;
            following.days.insert(date);
            if run.state == State::Distracted {
                following.distractions += 1;
                following.distraction_days.insert(date);
            }
        }
        match run.state {
            State::Distracted => {
                between.extend(focus_since);
                focus_since = Some(0);
                distracted_until = Some(run.end);
                let part = result.parts.entry(PartOfDay::at(run.start)).or_default();
                for exposure in [&mut result.overall, part] {
                    exposure.distractions += 1;
                    exposure.distraction_days.insert(date);
                }
            }
            State::Focused => {
                refocus.extend(distracted_until.take().map(|until| time::seconds(until, run.start)));
                if let Some(focused) = &mut focus_since {
                    *focused += run.seconds;
                }
            }
            State::Neutral => {}
        }
        previous = Some(run);
    }

    let distraction = lengths(State::Distracted);
    result.averages = Averages {
        focus: reliable(&lengths(State::Focused)),
        distraction: reliable(&distraction),
        refocus: reliable(&refocus),
    };
    result.typical_distraction = mean(&distraction);
    let minutes = runs.iter().map(|run| run.seconds).sum::<i64>() as f64 / 60.0;
    if minutes > 0.0 {
        result.switches_per_minute = runs.iter().map(|run| run.switches).sum::<i64>() as f64 / minutes;
    }
    result.between_distractions = reliable(&between).map(|average| (average, between.len()));
    result
}

impl Patterns {
    /// Compare this moment with the user's own past. This describes history; it
    /// is not a probability.
    pub fn outlook(&self, now: NaiveDateTime, state: Option<State>) -> Outlook {
        let unknown = || Outlook {
            risk: Risk::Unknown,
            summary: "Not enough history yet. This fills in after a few days of use.".into(),
            reasons: Vec::new(),
        };
        let overall = self.overall.rate();
        if self.overall.seconds < 3 * 3600 || self.overall.distractions < 5 || self.overall.days.len() < 3 {
            return unknown();
        }

        let part = PartOfDay::at(now);
        let usual = self.parts.get(&part).cloned().unwrap_or_default();
        let rate = usual.rate();
        let time_known = usual.seconds >= 5400
            && usual.days.len() >= 3
            && usual.distractions >= 3
            && usual.distraction_days.len() >= 3;
        let time_raised = time_known && rate >= overall * 1.5 && rate - overall >= 0.5;
        let time_strong = time_raised
            && usual.seconds >= 10_800
            && usual.distractions >= 8
            && usual.distraction_days.len() >= 5
            && rate >= overall * 2.0
            && rate - overall >= 1.0;

        let after = state.and_then(|state| self.after.get(&state)).cloned().unwrap_or_default();
        let share = |part: i64, whole: i64| if whole > 0 { part as f64 / whole as f64 } else { 0.0 };
        let typical = share(
            self.after.values().map(|item| item.distractions).sum(),
            self.after.values().map(|item| item.chances).sum(),
        );
        let chance = share(after.distractions, after.chances);
        let after_known = after.chances >= 12
            && after.distractions >= 3
            && after.days.len() >= 3
            && after.distraction_days.len() >= 3;
        let after_raised = after_known && chance >= typical * 1.5 && chance - typical >= 0.15;
        let after_strong = after_raised
            && after.chances >= 24
            && after.distractions >= 6
            && after.distraction_days.len() >= 5
            && chance >= typical * 2.0
            && chance - typical >= 0.3;

        if !time_known && !after_known {
            return unknown();
        }
        let (risk, summary) = if time_strong || after_strong {
            (Risk::Elevated, "You have been distracted much more often than usual at times like this.")
        } else if time_raised || after_raised {
            (Risk::Moderate, "You have been distracted a little more often than usual at times like this.")
        } else {
            (Risk::Low, "Nothing in your history suggests this is a harder time to focus.")
        };
        let mut reasons = Vec::new();
        if time_raised {
            reasons.push(format!(
                "{} you were distracted {:.1} times as often as usual, over {} days.",
                part.phrase(),
                rate / overall,
                usual.days.len(),
            ));
        }
        if after_raised {
            let name = state.map_or("this", State::as_str);
            reasons.push(format!(
                "A distraction followed {name} time {} out of {} times.",
                after.distractions, after.chances,
            ));
        }
        if let Some((average, count)) = self.between_distractions {
            reasons.push(format!(
                "You usually get about {} minutes of focus between distractions, across {count} examples.",
                (average as f64 / 60.0).round(),
            ));
        }
        Outlook { risk, summary: summary.into(), reasons }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn at(text: &str) -> NaiveDateTime {
        time::parse(text).unwrap()
    }

    fn record(process: &str, title: &str, start: &str, seconds: i64) -> Activity {
        let start = at(start);
        Activity { process: process.into(), title: title.into(), start, seconds }
    }

    fn apps(activity: &[Activity]) -> Recorded {
        Recorded { activity: activity.to_vec(), ..Default::default() }
    }

    /// Alternating focus and distraction in the afternoon, calm mornings.
    fn several_days() -> Vec<Activity> {
        let mut records = Vec::new();
        for day in 1..=8 {
            records.push(record("code.exe", "", &format!("2026-05-{day:02}T08:00:00"), 7200));
            for round in 0..6 {
                let start = at(&format!("2026-05-{day:02}T14:00:00")) + Duration::minutes(round * 10);
                records.push(record("code.exe", "", &time::text(start), 480));
                records.push(record("steam.exe", "", &time::text(start + Duration::minutes(8)), 120));
            }
        }
        records
    }

    #[test]
    fn a_day_is_clipped_merged_and_added_up() {
        let records = [
            record("code.exe", "", "2026-05-03T23:50:00", 1200),
            record("notepad.exe", "", "2026-05-04T00:11:00", 540),
            record("steam.exe", "", "2026-05-04T01:00:00", 600),
        ];
        let day = pc_day(&apps(&records), &Rules::default(), at("2026-05-04T01:05:00"));
        assert_eq!(day.totals, Split { focused: 1140, neutral: 0, distracted: 300 });
        assert_eq!(day.segments.len(), 2);
        assert_eq!((day.segments[0].start, day.segments[0].end), (0.0, 20.0));
        assert_eq!(day.longest_focus, 1200);
        assert_eq!(day.apps[0].name, "code.exe");
    }

    #[test]
    fn a_record_across_midnight_counts_on_both_days() {
        let records = [record("code.exe", "", "2026-05-03T23:30:00", 3600)];
        let trends = trends(&apps(&records), &Rules::default(), at("2026-05-04T12:00:00"));
        assert_eq!(trends.week.len(), 7);
        assert_eq!((trends.week[5].totals.focused, trends.week[6].totals.focused), (1800, 1800));
        // 3 May 2026 is a Sunday.
        assert_eq!((trends.heatmap[6][23], trends.heatmap[0][0]), (1800, 1800));
    }

    fn span(start: &str, end: &str, state: State) -> Span {
        Span { start: at(&format!("2026-05-04T{start}")), end: at(&format!("2026-05-04T{end}")), state }
    }

    #[test]
    fn the_score_is_the_share_of_focus() {
        let score = |focused, neutral, distracted| Split { focused, neutral, distracted }.score();
        assert_eq!([score(600, 0, 0), score(0, 600, 0), score(0, 0, 600)], [Some(100), Some(50), Some(0)]);
        assert_eq!((score(300, 200, 100), score(59, 0, 0)), (Some(67), None));
    }

    #[test]
    fn conversations_change_what_a_moment_counts_as() {
        use State::*;
        let apps = [
            span("09:00:00", "09:10:00", Focused),
            span("09:10:00", "09:20:00", Neutral),
            span("09:20:00", "09:30:00", Distracted),
        ];
        let talk = [
            span("09:02:00", "09:04:00", Distracted),
            span("09:05:00", "09:06:00", Neutral),
            span("09:12:00", "09:14:00", Focused),
            span("09:24:00", "09:26:00", Focused),
            span("09:28:00", "09:33:00", Distracted),
        ];
        let spans = judged(&apps, &talk);
        assert_eq!(add_up(&spans), Split { focused: 10 * 60, neutral: 8 * 60, distracted: 15 * 60 });
        assert!(spans.windows(2).all(|pair| pair[0].end == pair[1].start), "no gaps or overlaps");
        assert_eq!(judged(&[], &talk[..2]), talk[..1], "talk counts without any app");
    }

    #[test]
    fn distracting_sites_are_named() {
        let records = [
            record("chrome.exe", "Funny cats - YouTube - Google Chrome", "2026-05-04T09:00:00", 600),
            record("chrome.exe", "Pull requests - GitHub - Google Chrome", "2026-05-04T09:10:00", 300),
        ];
        let day = pc_day(&apps(&records), &Rules::default(), at("2026-05-04T10:00:00"));
        let names: Vec<_> = day.apps.iter().map(|app| app.name.as_str()).collect();
        assert_eq!(names, ["youtube", "chrome.exe"]);
    }

    #[test]
    fn a_day_includes_its_conversations() {
        let records = [record("code.exe", "", "2026-05-04T09:00:00", 600)];
        let talk = [span("09:08:00", "09:12:00", State::Distracted)];
        let recorded = Recorded { activity: records.to_vec(), talk: talk.to_vec(), ..Default::default() };
        let day = pc_day(&recorded, &Rules::default(), at("2026-05-04T10:00:00"));
        assert_eq!(day.totals, Split { focused: 480, neutral: 0, distracted: 240 });
        assert_eq!((day.score, day.talk.distracted, day.apps[0].seconds), (Some(67), 240, 600));
        let week = trends(&recorded, &Rules::default(), at("2026-05-04T10:00:00")).week;
        assert_eq!((week[6].totals, week[6].score), (day.totals, day.score));
    }

    #[test]
    fn only_distracting_phone_use_in_a_focus_session_counts() {
        let used = |package: &str, start: &str, seconds| PhoneUse {
            package: package.into(),
            label: package.into(),
            started_ms: time::epoch_ms(at(&format!("2026-05-04T{start}"))),
            seconds,
            state: None,
        };
        let uses = [
            used("Instagram", "08:58:00", 240),
            used("Calculator", "09:05:00", 60),
            used("TikTok", "09:01:00", 120),
            used("Instagram", "11:00:00", 600),
        ];
        let focus = [(at("2026-05-04T09:00:00"), at("2026-05-04T09:25:00"))];
        let now = at("2026-05-04T12:00:00");
        let phone = phone_spans(&uses, &focus, &Rules::default(), now);
        assert_eq!(phone, [span("09:00:00", "09:03:00", State::Distracted)], "cut to the session and joined");

        let mut recorded = Recorded { phone, ..Default::default() };
        let day = pc_day(&recorded, &Rules::default(), now);
        assert_eq!((day.score, day.phone), (None, 0), "a phone alone gives no score");
        recorded.activity = vec![record("code.exe", "", "2026-05-04T09:00:00", 1200)];
        let day = pc_day(&recorded, &Rules::default(), now);
        assert_eq!(day.totals, Split { focused: 1020, neutral: 0, distracted: 180 });
        assert_eq!((day.score, day.phone), (Some(85), 180));

        // Mail on the phone is work, even with the PC left alone.
        let mail = PhoneUse { state: Some(State::Focused), ..used("Gmail", "09:20:00", 120) };
        recorded.phone = phone_spans(&[mail], &focus, &Rules::default(), now);
        let day = pc_day(&recorded, &Rules::default(), now);
        assert_eq!(day.totals, Split { focused: 1320, neutral: 0, distracted: 0 });
        assert_eq!((day.score, day.phone), (Some(100), 0));
    }

    #[test]
    fn a_phone_day_says_what_it_was_used_for_and_when() {
        let used = |package: &str, start: &str, seconds, state| PhoneUse {
            package: format!("com.{package}"),
            label: package.into(),
            started_ms: time::epoch_ms(at(&format!("2026-05-04T{start}"))),
            seconds,
            state: Some(state),
        };
        let uses = [
            used("Gmail", "09:00:00", 300, State::Focused),
            used("Gmail", "09:05:10", 50, State::Focused),
            used("Instagram", "09:10:00", 200, State::Distracted),
            used("Chrome", "10:00:00", 100, State::Neutral),
        ];
        let pc = [record("code.exe", "", "2026-05-04T09:11:00", 600)];
        let day = phone_day(&uses, &[], &pc, &Rules::default(), at("2026-05-04T12:00:00"));
        assert_eq!(day.totals, Split { focused: 350, neutral: 100, distracted: 200 });
        assert_eq!((day.score, day.beside_pc), (Some(62), 140));
        let visits: Vec<_> = day.visits.iter().map(|visit| (visit.name.as_str(), visit.seconds)).collect();
        assert_eq!(visits, [("Chrome", 100), ("Instagram", 200), ("Gmail", 360)]);
        assert_eq!((day.apps[0].package.as_str(), day.apps[0].seconds), ("com.Gmail", 350));

        let rules = Rules::new([(RuleKind::App, "com.instagram".into(), State::Neutral)]);
        let day = phone_day(&uses, &[], &pc, &rules, at("2026-05-04T12:00:00"));
        assert_eq!(day.totals.distracted, 0, "the user's own choice wins");
    }

    #[test]
    fn overlapping_records_are_not_counted_twice() {
        let records =
            [record("code.exe", "", "2026-05-04T09:00:00", 600), record("excel.exe", "", "2026-05-04T09:05:00", 600)];
        let runs = runs(&records, &Rules::default());
        assert_eq!((runs.len(), runs[0].seconds), (1, 900));
    }

    #[test]
    fn averages_need_three_examples() {
        let two =
            [record("code.exe", "", "2026-05-04T09:00:00", 600), record("code.exe", "", "2026-05-04T10:00:00", 600)];
        assert_eq!(patterns(&two, &Rules::default()).averages, Averages::default());
        let averages = patterns(&several_days(), &Rules::default()).averages;
        assert_eq!((averages.distraction, averages.refocus), (Some(120), Some(0)));
    }

    #[test]
    fn the_outlook_reflects_harder_hours() {
        let patterns = patterns(&several_days(), &Rules::default());
        let morning = patterns.outlook(at("2026-05-09T09:00:00"), None);
        let afternoon = patterns.outlook(at("2026-05-09T14:00:00"), None);
        assert_eq!(morning.risk, Risk::Unknown);
        assert_eq!(afternoon.risk, Risk::Elevated);
        assert!(afternoon.reasons[0].starts_with("In the afternoon you were distracted 3.0 times"));
        assert_eq!(Patterns::default().outlook(at("2026-05-09T14:00:00"), None).risk, Risk::Unknown);
    }

    #[test]
    fn phone_use_during_focus_is_found() {
        let now = at("2026-05-04T12:00:00");
        let started_ms = time::epoch_ms(at("2026-05-04T09:20:00"));
        let records = [PhoneUse {
            package: "com.instagram.android".into(),
            label: "Instagram".into(),
            started_ms,
            seconds: 600,
            state: None,
        }];
        let focus = [(at("2026-05-04T09:00:00"), at("2026-05-04T09:25:00"))];
        let day = phone_day(&records, &focus, &[], &Rules::default(), now);
        assert_eq!((day.totals.distracted, day.focus_seconds, day.focus_opens), (600, 300, 1));
    }
}
