"""Daily totals and an hour-by-weekday view of recorded focus."""

from datetime import datetime, timedelta

from flask import jsonify

from baseline import get_valid_duration
from database import get_connection
from focus_engine import classify_activity


TREND_DAYS = 7
HEATMAP_DAYS = 28


def merge_segments(segments, gap_minutes=2):
    """Join neighbouring stretches of one kind so a day reads clearly."""
    merged = []
    for segment in sorted(segments, key=lambda item: item["start_minute"]):
        last = merged[-1] if merged else None
        if (
            last and last["state"] == segment["state"]
            and segment["start_minute"] - last["end_minute"] <= gap_minutes
        ):
            last["end_minute"] = max(last["end_minute"], segment["end_minute"])
        else:
            merged.append(dict(segment))
    return merged


def _build_today(today, now):
    """Return today's stretches as minutes since midnight, and its top apps."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT process, window_title, start_time, duration_seconds "
            "FROM activity_log WHERE start_time >= ? ORDER BY start_time",
            ((today - timedelta(hours=4)).isoformat(timespec="seconds"),),
        ).fetchall()
    finally:
        conn.close()
    segments = []
    apps = {}
    for row in rows:
        seconds = get_valid_duration(dict(row))
        try:
            started = datetime.fromisoformat(row["start_time"])
            begin = max(started, today)
            end = min(started + timedelta(seconds=seconds), now)
        except (TypeError, ValueError):
            continue
        used = (end - begin).total_seconds()
        if used <= 0:
            continue
        state = classify_activity(row["process"], row["window_title"])
        segments.append({
            "state": state,
            "start_minute": round((begin - today).total_seconds() / 60, 1),
            "end_minute": round((end - today).total_seconds() / 60, 1),
        })
        app = apps.setdefault((row["process"].lower(), state), {
            "process": row["process"], "state": state, "seconds": 0,
        })
        app["seconds"] += round(used)
    merged = merge_segments(segments)
    return {
        "segments": merged,
        "apps": sorted(apps.values(), key=lambda app: -app["seconds"])[:6],
        "longest_focus_seconds": round(60 * max(
            (item["end_minute"] - item["start_minute"]
             for item in merged if item["state"] == "focused"), default=0,
        )),
    }


def _hour_segments(start, end):
    while start < end:
        boundary = start.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        stop = min(boundary, end)
        yield start, (stop - start).total_seconds()
        start = stop


def build_trends(now=None):
    now = now or datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    first = today - timedelta(days=HEATMAP_DAYS - 1)
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT process, window_title, start_time, end_time, duration_seconds "
            "FROM activity_log WHERE end_time IS NOT NULL AND end_time >= ? "
            "ORDER BY start_time",
            (first.isoformat(timespec="seconds"),),
        ).fetchall()
    finally:
        conn.close()

    days = {
        (today - timedelta(days=offset)).date().isoformat(): {
            "focused": 0, "neutral": 0, "distracted": 0
        }
        for offset in reversed(range(TREND_DAYS))
    }
    heatmap = [[0] * 24 for _ in range(7)]
    for row in rows:
        seconds = get_valid_duration(dict(row))
        try:
            start = datetime.fromisoformat(row["start_time"])
        except (TypeError, ValueError):
            continue
        if seconds <= 0 or start.tzinfo is not None:
            continue
        state = classify_activity(row["process"], row["window_title"])
        for moment, part in _hour_segments(start, start + timedelta(seconds=seconds)):
            day = moment.date().isoformat()
            if day in days:
                days[day][state] += part
            if state == "focused" and moment >= first:
                heatmap[moment.weekday()][moment.hour] += part
    return {
        "days": [
            {"date": date, **{key: round(value) for key, value in totals.items()}}
            for date, totals in days.items()
        ],
        # Rows are Monday to Sunday; columns are hours 0 to 23.
        "focus_heatmap_seconds": [[round(cell) for cell in line] for line in heatmap],
        "heatmap_days": HEATMAP_DAYS,
        "today": _build_today(today, now),
    }


def register_trend_routes(app):
    @app.get("/api/trends")
    def trends():
        return jsonify(build_trends())
