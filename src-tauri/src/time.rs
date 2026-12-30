//! Stored times are local and timezone-free, as they always have been.

use chrono::{DateTime, Local, NaiveDateTime, NaiveTime, TimeZone};

const FORMAT: &str = "%Y-%m-%dT%H:%M:%S";

pub fn now() -> NaiveDateTime {
    Local::now().naive_local()
}

pub fn text(value: NaiveDateTime) -> String {
    value.format(FORMAT).to_string()
}

pub fn parse(value: &str) -> Option<NaiveDateTime> {
    NaiveDateTime::parse_from_str(value, "%Y-%m-%dT%H:%M:%S%.f").ok()
}

pub fn midnight(value: NaiveDateTime) -> NaiveDateTime {
    value.date().and_time(NaiveTime::MIN)
}

pub fn epoch_ms(value: NaiveDateTime) -> i64 {
    // During a clock change a local time can be missing or happen twice.
    Local
        .from_local_datetime(&value)
        .earliest()
        .map_or_else(|| value.and_utc().timestamp_millis(), |time: DateTime<Local>| time.timestamp_millis())
}

pub fn from_epoch_ms(value: i64) -> Option<NaiveDateTime> {
    Local.timestamp_millis_opt(value).single().map(|time| time.naive_local())
}

/// Whole seconds from one time to another, never negative.
pub fn seconds(from: NaiveDateTime, to: NaiveDateTime) -> i64 {
    (to - from).num_seconds().max(0)
}
