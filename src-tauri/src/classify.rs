//! Decides whether an app or site counts as focus, neutral, or distracting.
//!
//! Order of precedence: the user's own rules, then the site a browser is
//! showing, then the built-in lists. Anything unclear stays neutral.

use std::collections::HashMap;
use std::sync::LazyLock;

use regex::Regex;
use serde::{Deserialize, Serialize};
use ts_rs::TS;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize, TS)]
#[serde(rename_all = "lowercase")]
#[ts(export)]
pub enum State {
    Focused,
    Neutral,
    Distracted,
}

impl State {
    pub fn as_str(self) -> &'static str {
        match self {
            State::Focused => "focused",
            State::Neutral => "neutral",
            State::Distracted => "distracted",
        }
    }

    pub fn parse(value: &str) -> Option<State> {
        match value {
            "focused" => Some(State::Focused),
            "neutral" => Some(State::Neutral),
            "distracted" => Some(State::Distracted),
            _ => None,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize, TS)]
#[serde(rename_all = "lowercase")]
#[ts(export)]
pub enum RuleKind {
    App,
    Site,
}

impl RuleKind {
    pub fn as_str(self) -> &'static str {
        match self {
            RuleKind::App => "app",
            RuleKind::Site => "site",
        }
    }
}

/// What a user's correction of the current activity should apply to.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, TS)]
#[ts(export)]
pub struct Target {
    pub kind: RuleKind,
    pub pattern: String,
}

const FOCUSED_APPS: &[&str] = &[
    "code.exe",
    "cursor.exe",
    "windsurf.exe",
    "pycharm64.exe",
    "idea64.exe",
    "webstorm64.exe",
    "clion64.exe",
    "rider64.exe",
    "rustrover64.exe",
    "studio64.exe",
    "devenv.exe",
    "sublime_text.exe",
    "notepad++.exe",
    "notepad.exe",
    "windowsterminal.exe",
    "postman.exe",
    "rstudio.exe",
    "matlab.exe",
    "winword.exe",
    "excel.exe",
    "powerpnt.exe",
    "onenote.exe",
    "obsidian.exe",
    "notion.exe",
    "acrobat.exe",
    "acrord32.exe",
    "figma.exe",
    "photoshop.exe",
    "illustrator.exe",
    "blender.exe",
];
const DISTRACTING_APPS: &[&str] = &[
    "netflix.exe",
    "steam.exe",
    "steamwebhelper.exe",
    "epicgameslauncher.exe",
    "robloxplayerbeta.exe",
    "instagram.exe",
    "tiktok.exe",
];
const BROWSERS: &[&str] =
    &["chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "brave.exe", "vivaldi.exe", "arc.exe"];
const DISTRACTING_SITES: &[&str] = &[
    "youtube",
    "instagram",
    "facebook",
    "twitter",
    "x.com",
    "reddit",
    "netflix",
    "twitch",
    "prime video",
    "hotstar",
    "disney+",
    "tiktok",
    "snapchat",
    "pinterest",
    "9gag",
];
const FOCUSED_SITES: &[&str] = &[
    "github",
    "gitlab",
    "stackoverflow",
    "stack overflow",
    "google docs",
    "google drive",
    "google sheets",
    "google slides",
    "google colab",
    "notion",
    "leetcode",
    "hackerrank",
    "geeksforgeeks",
    "w3schools",
    "kaggle",
    "coursera",
    "udemy",
    "khan academy",
    "edx",
    "nptel",
    "mdn",
    "chatgpt",
    "claude",
    "overleaf",
    "jupyter",
    "wikipedia",
];
/// Video sites host both lectures and entertainment, so the title decides.
const LEARNING_WORDS: &[&str] = &[
    "tutorial",
    "lecture",
    "course",
    "crash course",
    "full course",
    "explained",
    "lesson",
    "how to code",
    "programming",
    "documentation",
    "exam",
    "revision",
    "nptel",
];
const MEDIA_APPS: &[&str] = &["vlc.exe", "netflix.exe", "mpv.exe", "zoom.exe", "ms-teams.exe"];
const MEDIA_SITES: &[&str] = &[
    "youtube",
    "netflix",
    "prime video",
    "hotstar",
    "disney+",
    "twitch",
    "coursera",
    "udemy",
    "khan academy",
    "nptel",
    "google meet",
    "meet",
];

static BROWSER_SUFFIX: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)\s+[-\u{2013}\u{2014}]\s+(?:google chrome|microsoft\W*edge|mozilla firefox|opera|brave|vivaldi|arc)\s*$",
    )
    .unwrap()
});
static PROFILE_SUFFIX: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\s+[-\u{2013}\u{2014}]\s+(?:personal|work|profile \d+)\s*$").unwrap());
static SEPARATOR: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\s+[-\u{2013}\u{2014}|\u{2022}\u{b7}/]\s+").unwrap());

/// Match a whole name, so "x.com" is not found inside "netflix.com".
fn contains(text: &str, name: &str) -> bool {
    let word = |c: char| c.is_alphanumeric() || c == '_';
    text.match_indices(name).any(|(at, _)| {
        let before = text[..at].chars().next_back();
        let after = text[at + name.len()..].chars().next();
        !before.is_some_and(|c| word(c) || c == '.') && !after.is_some_and(word)
    })
}

/// The longest match wins, so results never depend on list order.
fn first_match<'a>(text: &str, names: impl IntoIterator<Item = &'a str>) -> Option<&'a str> {
    names
        .into_iter()
        .filter(|name| contains(text, name))
        .min_by(|a, b| b.chars().count().cmp(&a.chars().count()).then(a.cmp(b)))
}

/// Remove the browser's own name from a window title.
fn page_title(title: &str) -> String {
    let title = title.replace('\u{200b}', "");
    let title = BROWSER_SUFFIX.replace(title.trim(), "");
    PROFILE_SUFFIX.replace(&title, "").trim().to_string()
}

/// The site part of a page title, which sites put last.
fn site_label(title: &str) -> String {
    let title = page_title(title);
    let label = SEPARATOR.split(&title).map(str::trim).filter(|part| !part.is_empty()).last();
    label.unwrap_or("").to_string()
}

fn site_state(text: &str, full_title: &str) -> Option<State> {
    if let Some(site) = first_match(text, DISTRACTING_SITES.iter().copied()) {
        let lesson = site == "youtube" && first_match(full_title, LEARNING_WORDS.iter().copied()).is_some();
        return Some(if lesson { State::Focused } else { State::Distracted });
    }
    first_match(text, FOCUSED_SITES.iter().copied()).map(|_| State::Focused)
}

pub fn target(process: &str, title: &str) -> Option<Target> {
    let process = process.trim().to_lowercase();
    if process.is_empty() || process == "unknown" {
        return None;
    }
    if !BROWSERS.contains(&process.as_str()) {
        return Some(Target { kind: RuleKind::App, pattern: process });
    }
    let label = site_label(title).to_lowercase();
    let known = first_match(&label, DISTRACTING_SITES.iter().chain(FOCUSED_SITES).copied());
    let pattern = known.map(str::to_string).unwrap_or(label);
    (!pattern.is_empty() && pattern.chars().count() <= 80).then_some(Target { kind: RuleKind::Site, pattern })
}

/// Watching a video or call is normal without touching the keyboard or mouse.
pub fn is_media(process: &str, title: &str) -> bool {
    let process = process.to_lowercase();
    MEDIA_APPS.contains(&process.as_str())
        || BROWSERS.contains(&process.as_str())
            && first_match(&page_title(title).to_lowercase(), MEDIA_SITES.iter().copied()).is_some()
}

/// The user's saved categories.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Rules {
    apps: HashMap<String, State>,
    sites: HashMap<String, State>,
}

impl Rules {
    pub fn new(rules: impl IntoIterator<Item = (RuleKind, String, State)>) -> Self {
        let mut result = Rules::default();
        for (kind, pattern, state) in rules {
            let group = match kind {
                RuleKind::App => &mut result.apps,
                RuleKind::Site => &mut result.sites,
            };
            group.insert(pattern.trim().to_lowercase(), state);
        }
        result
    }

    fn site_rule(&self, text: &str) -> Option<State> {
        first_match(text, self.sites.keys().map(String::as_str)).map(|name| self.sites[name])
    }

    pub fn classify(&self, process: &str, title: &str) -> State {
        let process = process.trim().to_lowercase();
        if let Some(state) = self.apps.get(&process) {
            return *state;
        }
        if BROWSERS.contains(&process.as_str()) {
            let full = page_title(title).to_lowercase();
            let site = site_label(title).to_lowercase();
            return [&site, &full]
                .into_iter()
                .find_map(|text| self.site_rule(text).or_else(|| site_state(text, &full)))
                .unwrap_or(State::Neutral);
        }
        if FOCUSED_APPS.contains(&process.as_str()) {
            State::Focused
        } else if DISTRACTING_APPS.contains(&process.as_str()) {
            State::Distracted
        } else {
            State::Neutral
        }
    }

    /// The user's own category for a phone app, if they chose one.
    pub fn phone_rule(&self, package: &str, label: &str) -> Option<State> {
        let app = self.apps.get(&package.trim().to_lowercase()).copied();
        app.or_else(|| self.site_rule(&label.trim().to_lowercase()))
    }

    /// The user's rules come first, then what the phone itself made of the app.
    /// Earlier versions of the phone app sent no opinion of their own.
    pub fn classify_phone(&self, package: &str, label: &str, suggested: Option<State>) -> State {
        let label = label.trim().to_lowercase();
        self.phone_rule(package, &label)
            .or(suggested)
            .or_else(|| (label == "x").then_some(State::Distracted))
            .or_else(|| site_state(&label, &label))
            .unwrap_or(State::Neutral)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn built_in_apps_and_sites() {
        let rules = Rules::default();
        for (process, title, expected) in [
            ("Code.exe", "main.rs", State::Focused),
            ("steam.exe", "Store", State::Distracted),
            ("explorer.exe", "Files", State::Neutral),
            ("chrome.exe", "Funny cats - YouTube - Google Chrome", State::Distracted),
            ("chrome.exe", "Rust tutorial - YouTube - Google Chrome", State::Focused),
            ("msedge.exe", "Pull request · GitHub - Personal - Microsoft\u{200b} Edge", State::Focused),
            ("chrome.exe", "How phlox.com works - Blog - Google Chrome", State::Neutral),
            ("chrome.exe", "New Tab - Google Chrome", State::Neutral),
        ] {
            assert_eq!(rules.classify(process, title), expected, "{process} {title}");
        }
    }

    #[test]
    fn the_site_beats_words_in_the_page_title() {
        let title = "Why I left Instagram - Stack Overflow - Google Chrome";
        assert_eq!(Rules::default().classify("chrome.exe", title), State::Focused);
    }

    #[test]
    fn user_rules_win_on_both_devices() {
        let rules = Rules::new([
            (RuleKind::Site, "YouTube".into(), State::Neutral),
            (RuleKind::App, "code.exe".into(), State::Distracted),
        ]);
        assert_eq!(rules.classify("chrome.exe", "Cats - YouTube - Google Chrome"), State::Neutral);
        assert_eq!(rules.classify("CODE.EXE", ""), State::Distracted);
        assert_eq!(
            rules.classify_phone("com.google.android.youtube", "YouTube", Some(State::Distracted)),
            State::Neutral
        );
        let built_in = Rules::default();
        assert_eq!(built_in.classify_phone("com.twitter.android", "X", None), State::Distracted);
        assert_eq!(built_in.classify_phone("com.google.android.gm", "Gmail", Some(State::Focused)), State::Focused);
    }

    #[test]
    fn corrections_target_the_site_or_the_app() {
        let site = target("chrome.exe", "Cats - YouTube - Google Chrome").unwrap();
        assert_eq!((site.kind, site.pattern.as_str()), (RuleKind::Site, "youtube"));
        assert_eq!(target("Spotify.exe", "Song").unwrap().pattern, "spotify.exe");
        assert_eq!(target("Unknown", ""), None);
    }
}
