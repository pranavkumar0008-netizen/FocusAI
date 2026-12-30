//! A cautious guess at what a check-in was about, from its words alone.

use std::sync::LazyLock;

use regex::Regex;
use serde::Serialize;
use ts_rs::TS;

pub const MAX_CHARACTERS: usize = 5000;

#[derive(Clone, Debug, PartialEq, Serialize, TS)]
#[ts(export)]
pub struct VoiceSummary {
    pub label: String,
    pub summary: String,
}

fn topic(words: &str) -> Regex {
    Regex::new(&format!(r"(?i)\b(?:{words})\b")).expect("topic words form a valid pattern")
}

/// Each topic, with how strongly it points to work.
static WORK: LazyLock<Vec<(Regex, i32)>> = LazyLock::new(|| {
    vec![
        (
            topic(
                "python|javascript|typescript|rust|programming|coding|code|debugging|debug|software|api|algorithm|machine learning|svm|dataset|data set|mathematics|maths|calculus|physics|game engines?",
            ),
            2,
        ),
        (
            topic(
                "study|studying|studied|exam|exams|assignment|coursework|homework|lecture|college|class|semester|thesis",
            ),
            2,
        ),
        (
            topic(
                "debug|debugging|build|building|implement|implementing|solve|solving|research|researching|write documentation|prepare|preparing|working on|finish|finishing",
            ),
            2,
        ),
        (topic("project|repository|codebase|report|lab work|presentation"), 1),
        (topic("tutorial|documentation|learn|learning|research|researching|practice|revise|revising"), 1),
    ]
});
static SOCIAL: LazyLock<Regex> = LazyLock::new(|| {
    topic(
        "friend|friends|relationship|dating|date|party|parties|dinner|weekend plans|vacation|personal errands|chatting|catch up",
    )
});
static FUN: LazyLock<Regex> =
    LazyLock::new(|| topic("movie|film|show|music|concert|game|gaming|video game|watching|play a game|playing a game"));
static FEEDS: LazyLock<Regex> =
    LazyLock::new(|| topic("social media|instagram|tiktok|facebook|reddit|twitter|snapchat"));
static SHOPPING: LazyLock<Regex> = LazyLock::new(|| topic("shopping|shop|buying|buy|online store|add to cart"));
static REPEATED: LazyLock<Regex> = LazyLock::new(|| {
    topic("again and again|kept scrolling|keep scrolling|for hours|all day|can't stop|cannot stop|repeatedly")
});

pub fn analyse(text: &str) -> VoiceSummary {
    let matched: Vec<i32> = WORK.iter().filter(|(topic, _)| topic.is_match(text)).map(|(_, weight)| *weight).collect();
    let work: i32 = matched.iter().sum();
    let [social, fun, feeds, shopping, repeated] =
        [&SOCIAL, &FUN, &FEEDS, &SHOPPING, &REPEATED].map(|topic| topic.is_match(text));
    let personal = 2 * i32::from(social) + i32::from(fun) + i32::from(feeds) + i32::from(shopping);

    let (label, summary) = if work >= 3 && matched.len() >= 2 && work > personal {
        ("Work or study", "It sounds like you are working or learning.")
    } else if repeated && personal > 0 && personal >= work || (feeds || shopping) && work < 3 {
        ("Possible distraction", "You mentioned things that can pull attention away, such as social media or shopping.")
    } else if personal > 0 {
        ("Personal", "It sounds like personal or social time.")
    } else {
        ("Not clear", "There were not enough clues to tell. Try saying what you are working on.")
    };
    VoiceSummary { label: label.into(), summary: summary.into() }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn check_ins_are_understood() {
        for (text, expected) in [
            ("I am debugging the Python code for my project", "Work or study"),
            ("I keep scrolling Instagram for hours", "Possible distraction"),
            ("Dinner with friends tonight", "Personal"),
            ("Hello there", "Not clear"),
            ("I am building a game engine and learning algorithms", "Work or study"),
        ] {
            assert_eq!(analyse(text).label, expected, "{text}");
        }
    }
}
