"""Daily totals and an hour-by-weekday view of recorded focus."""

from datetime import datetime, timedelta

from flask import jsonify

from baseline import get_valid_duration
from database import get_connection
from focus_engine import classify_activity


TREND_DAYS = 7
HEATMAP_DAYS = 28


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
    }


def register_trend_routes(app):
    @app.get("/api/trends")
    def trends():
        return jsonify(build_trends())
