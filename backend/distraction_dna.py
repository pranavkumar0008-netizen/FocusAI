"""Deterministic historical behavior summaries from stored FocusAI data."""

from collections import Counter, defaultdict
import copy
from datetime import datetime, timedelta
import threading
import time

from baseline import (
    MAX_ACTIVITY_DURATION_SECONDS,
    build_sessions,
    classify_activity,
    get_activity_history,
    get_valid_duration,
)
from database import (
    get_user_focus_sessions_for_analytics,
    get_user_focus_summary,
)


MIN_PATTERN_SAMPLES = 3
MIN_PATTERN_DAYS = 2
MIN_TREND_DAYS = 5
MIN_TIME_PATTERN_DAYS = 3
MIN_TIME_PATTERN_EXPOSURE_SECONDS = 1800
MIN_SESSION_COMPARISON_SESSIONS = 3
MIN_SESSION_COMPARISON_EXPOSURE_SECONDS = 1800
TIME_OF_DAY_BUCKETS = ("morning", "afternoon", "evening", "night")
MAX_SESSION_GAP_SECONDS = 60
DISTRACTION_DNA_CACHE_SECONDS = 60

_cache_lock = threading.Lock()
_cached_result = None
_cached_prediction_inputs = None
_cached_at = None


class DistractionDnaUnavailableError(Exception):
    """Raised when persisted history could not be read or analyzed."""


def _parse_datetime(value):
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _seconds_between(start, end):
    start_time = _parse_datetime(start)
    end_time = _parse_datetime(end)
    if start_time is None or end_time is None:
        return None
    try:
        return (end_time - start_time).total_seconds()
    except (TypeError, OverflowError):
        return None


def _time_of_day(value):
    parsed = _parse_datetime(value)
    if parsed is None:
        return "unknown"
    hour = parsed.hour
    if 6 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "afternoon"
    if 18 <= hour < 22:
        return "evening"
    return "night"


def _non_overlapping_usage_records(activities, quality):
    """Clip valid intervals into a single observed timeline for new aggregates."""
    usage_records = []
    previous_end = None

    for record in sorted(
        activities,
        key=lambda item: (item["_dna_start"], item.get("id", 0)),
    ):
        start = record["_dna_start"]
        interval_end = record["_dna_end"]
        interval_seconds = max(0, int((interval_end - start).total_seconds()))
        usable_seconds = min(record["_dna_duration"], interval_seconds)
        measured_end = start + timedelta(seconds=usable_seconds)
        clipped_start = max(start, previous_end) if previous_end else start

        if clipped_start > start:
            quality["overlap_seconds_removed"] += int(
                (min(clipped_start, measured_end) - start).total_seconds()
            )
            quality["overlap_adjusted_records"] += 1

        if measured_end <= clipped_start:
            quality["excluded_fully_overlapped_records"] += 1
            previous_end = max(previous_end, measured_end) if previous_end else measured_end
            continue

        usage = dict(record)
        usage["start_time"] = clipped_start.isoformat(timespec="seconds")
        usage["end_time"] = measured_end.isoformat(timespec="seconds")
        usage["duration_seconds"] = int(
            (measured_end - clipped_start).total_seconds()
        )
        usage["_dna_start"] = clipped_start
        usage["_dna_end"] = measured_end
        usage["_dna_duration"] = usage["duration_seconds"]
        usage["_usage_start"] = clipped_start
        usage["_usage_end"] = measured_end
        usage["_usage_duration"] = usage["duration_seconds"]
        usage_records.append(usage)
        previous_end = max(previous_end, measured_end) if previous_end else measured_end

    return usage_records


def _next_time_boundary(value):
    boundaries = [6, 12, 18, 22]
    candidates = [
        value.replace(hour=hour, minute=0, second=0, microsecond=0)
        for hour in boundaries
    ]
    candidates.append(
        (value + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
    )
    return min(boundary for boundary in candidates if boundary > value)


def _iter_local_time_segments(start, end):
    """Split a local-naive interval at bucket and midnight boundaries."""
    cursor = start
    while cursor < end:
        segment_end = min(end, _next_time_boundary(cursor))
        seconds = int((segment_end - cursor).total_seconds())
        if seconds > 0:
            yield _time_of_day(cursor.isoformat()), cursor.date().isoformat(), seconds
        cursor = segment_end


def _build_time_of_day_patterns(bucket_totals, overall_focus, overall_distraction,
                                overall_days):
    overall_exposure = overall_focus + overall_distraction
    overall_available = (
        len(overall_days) >= MIN_TIME_PATTERN_DAYS
        and overall_exposure >= MIN_TIME_PATTERN_EXPOSURE_SECONDS
    )
    overall_share = (
        overall_distraction / overall_exposure
        if overall_available and overall_exposure > 0 else None
    )
    buckets = []

    for name in TIME_OF_DAY_BUCKETS:
        totals = bucket_totals.get(name, {
            "focused_seconds": 0,
            "distracted_seconds": 0,
            "observed_days": set(),
            "distraction_episodes": 0,
        })
        exposure = totals["focused_seconds"] + totals["distracted_seconds"]
        observed_days = len(totals["observed_days"])
        available = (
            overall_available
            and observed_days >= MIN_TIME_PATTERN_DAYS
            and exposure >= MIN_TIME_PATTERN_EXPOSURE_SECONDS
        )
        share = (
            totals["distracted_seconds"] / exposure
            if available and exposure > 0 else None
        )
        if not available:
            comparison = "insufficient_data"
        elif share - overall_share >= 0.10:
            comparison = "above_observed_average"
        elif overall_share - share >= 0.10:
            comparison = "below_observed_average"
        else:
            comparison = "similar_to_observed_average"

        buckets.append({
            "time_of_day": name,
            "focused_seconds": totals["focused_seconds"],
            "distracted_seconds": totals["distracted_seconds"],
            "classified_exposure_seconds": exposure,
            "distraction_episode_count": totals["distraction_episodes"],
            "observed_days": observed_days,
            "tracked_distraction_share": round(share, 3) if share is not None else None,
            "comparison_to_observed_average": comparison,
            "available": available,
        })

    return {
        "available": overall_available,
        "overall": {
            "focused_seconds": overall_focus,
            "distracted_seconds": overall_distraction,
            "classified_exposure_seconds": overall_exposure,
            "observed_days": len(overall_days),
            "tracked_distraction_share": (
                round(overall_share, 3) if overall_share is not None else None
            ),
        },
        "buckets": buckets,
        "minimum_observed_days": MIN_TIME_PATTERN_DAYS,
        "minimum_exposure_seconds": MIN_TIME_PATTERN_EXPOSURE_SECONDS,
        "comparison_threshold_percentage_points": 10,
        "time_basis": (
            "Stored local timestamps are timezone-naive. Activity is split at "
            "time-of-day and midnight boundaries; neutral-classified time is "
            "excluded from the distraction share."
        ),
        "message": (
            None if overall_available else
            "At least 3 observed days and 30 minutes of classified activity are needed for a time-of-day comparison."
        ),
    }


def _build_application_usage(usage_records):
    apps = defaultdict(lambda: {
        "process": "Unknown",
        "observed_seconds": 0,
        "focused_seconds": 0,
        "distracted_seconds": 0,
        "neutral_seconds": 0,
        "record_count": 0,
    })
    total_seconds = 0

    for record in usage_records:
        process = str(record.get("process") or "Unknown")
        key = process.casefold()
        app = apps[key]
        app["process"] = process
        duration = record["_usage_duration"]
        app["observed_seconds"] += duration
        app[f"{record['_dna_state']}_seconds"] += duration
        app["record_count"] += 1
        total_seconds += duration

    rows = sorted(
        apps.values(),
        key=lambda item: (-item["observed_seconds"], item["process"].casefold()),
    )
    return {
        "available": bool(rows),
        "total_observed_seconds": total_seconds,
        "record_count": len(usage_records),
        "application_count": len(rows),
        "applications": rows,
        "message": None if rows else "No valid completed activity records are available yet.",
        "note": (
            "Observed process usage is not itself evidence of distraction. "
            "Focus and distraction durations use the existing activity classifier."
        ),
    }


def _build_focus_session_comparison(usage_records, manual_sessions):
    intervals = []
    excluded_incomplete = 0
    excluded_invalid = 0
    completed_count = 0
    ended_early_count = 0

    for session in manual_sessions or []:
        if session.get("status") not in {"completed", "ended_early"}:
            excluded_incomplete += 1
            continue
        start = _parse_datetime(session.get("started_at"))
        end = _parse_datetime(session.get("finished_at"))
        if (
            start is None or end is None or start.tzinfo is not None
            or end.tzinfo is not None or end <= start
        ):
            excluded_invalid += 1
            continue
        intervals.append((start, end, session.get("status")))
        if session.get("status") == "completed":
            completed_count += 1
        else:
            ended_early_count += 1

    intervals.sort(key=lambda item: (item[0], item[1]))
    # Merge overlaps defensively so a malformed duplicate session cannot
    # count the same activity interval more than once.
    merged = []
    for start, end, _status in intervals:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))

    inside = {"focused_seconds": 0, "distracted_seconds": 0}
    outside = {"focused_seconds": 0, "distracted_seconds": 0}
    observed_session_indexes = set()
    first_possible_session = 0

    for record in usage_records:
        state = record["_dna_state"]
        if state not in {"focused", "distracted"}:
            continue
        start = record["_usage_start"]
        end = record["_usage_end"]
        inside_seconds = 0
        while (
            first_possible_session < len(merged)
            and merged[first_possible_session][1] <= start
        ):
            first_possible_session += 1
        for index in range(first_possible_session, len(merged)):
            session_start, session_end = merged[index]
            if session_start >= end:
                break
            overlap_start = max(start, session_start)
            overlap_end = min(end, session_end)
            if overlap_end > overlap_start:
                overlap_seconds = int((overlap_end - overlap_start).total_seconds())
                inside_seconds += overlap_seconds
                if overlap_seconds > 0:
                    observed_session_indexes.add(index)
        duration = record["_usage_duration"]
        inside[state + "_seconds"] += min(duration, inside_seconds)
        outside[state + "_seconds"] += max(0, duration - inside_seconds)

    def format_group(group):
        exposure = group["focused_seconds"] + group["distracted_seconds"]
        return {
            **group,
            "classified_exposure_seconds": exposure,
            "tracked_focus_share": (
                round(group["focused_seconds"] / exposure, 3)
                if exposure else None
            ),
        }

    inside_result = format_group(inside)
    outside_result = format_group(outside)
    available = (
        len(observed_session_indexes) >= MIN_SESSION_COMPARISON_SESSIONS
        and inside_result["classified_exposure_seconds"] >= MIN_SESSION_COMPARISON_EXPOSURE_SECONDS
        and outside_result["classified_exposure_seconds"] >= MIN_SESSION_COMPARISON_EXPOSURE_SECONDS
    )
    difference = None
    if available:
        difference = round(
            inside_result["tracked_focus_share"]
            - outside_result["tracked_focus_share"],
            3,
        )

    return {
        "available": available,
        "manual_focus_sessions": {
            **inside_result,
            "sessions_with_observed_classified_activity": len(observed_session_indexes),
            "finalized_completed_sessions": completed_count,
            "finalized_ended_early_sessions": ended_early_count,
        },
        "outside_recorded_focus_sessions": outside_result,
        "tracked_focus_share_difference": difference,
        "excluded_incomplete_sessions": excluded_incomplete,
        "excluded_invalid_sessions": excluded_invalid,
        "minimum_observed_sessions": MIN_SESSION_COMPARISON_SESSIONS,
        "minimum_exposure_seconds_per_group": MIN_SESSION_COMPARISON_EXPOSURE_SECONDS,
        "message": (
            None if available else
            "At least 3 finalized focus sessions with observed activity and 30 minutes of classified activity both during and outside those sessions are needed for comparison."
        ),
        "definition": (
            "Activity intervals are associated by timestamp overlap with finalized user-controlled focus sessions. "
            "The outside group may include breaks and unstructured time; this comparison does not show that sessions caused a change."
        ),
    }


def _prepare_activities(activities):
    usable = []
    quality = {
        "activity_records_total": len(activities),
        "activity_records_used": 0,
        "excluded_open_records": 0,
        "excluded_stale_records": 0,
        "excluded_invalid_duration_records": 0,
        "excluded_invalid_timestamp_records": 0,
        "overlap_adjusted_records": 0,
        "excluded_fully_overlapped_records": 0,
        "overlap_seconds_removed": 0,
    }

    for activity in activities:
        raw_duration = activity.get("duration_seconds")
        try:
            duration = int(raw_duration or 0)
        except (TypeError, ValueError, OverflowError):
            quality["excluded_invalid_duration_records"] += 1
            continue

        if duration > MAX_ACTIVITY_DURATION_SECONDS:
            quality["excluded_stale_records"] += 1
            continue

        if activity.get("end_time") is None:
            quality["excluded_open_records"] += 1
            continue

        if duration <= 0 or get_valid_duration(activity) <= 0:
            quality["excluded_invalid_duration_records"] += 1
            continue

        start_time = _parse_datetime(activity.get("start_time"))
        end_time = _parse_datetime(activity.get("end_time"))
        interval_seconds = _seconds_between(
            activity.get("start_time"),
            activity.get("end_time"),
        )
        if (
            start_time is None
            or end_time is None
            or interval_seconds is None
            or interval_seconds < 0
            or start_time.tzinfo is not None
            or end_time.tzinfo is not None
        ):
            quality["excluded_invalid_timestamp_records"] += 1
            continue

        record = dict(activity)
        record["_dna_state"] = classify_activity(
            activity.get("process", "Unknown"),
            activity.get("window_title", ""),
        )
        record["_dna_duration"] = duration
        record["_dna_start"] = start_time
        record["_dna_end"] = end_time
        usable.append(record)

    quality["activity_records_used"] = len(usable)
    return usable, quality


def _attach_session_records(activities, sessions):
    """Associate ordered records with the sessions built by baseline.py."""
    groups = []
    row_index = 0

    for session in sessions:
        session_start = _parse_datetime(session.get("start_time"))
        session_end = _parse_datetime(session.get("end_time"))
        members = []

        while row_index < len(activities):
            activity = activities[row_index]
            activity_start = activity["_dna_start"]
            activity_end = activity["_dna_end"]

            try:
                before_session = activity_start < session_start
                after_session = activity_end > session_end
            except TypeError:
                row_index += 1
                continue

            if before_session:
                row_index += 1
                continue
            if after_session:
                break

            if activity["_dna_state"] == session.get("state"):
                members.append(activity)
            row_index += 1

        groups.append({**session, "records": members})

    return groups


def _is_contiguous(sessions, start_index, end_index):
    for index in range(start_index, end_index):
        gap = _seconds_between(
            sessions[index].get("end_time"),
            sessions[index + 1].get("start_time"),
        )
        if gap is None or gap < 0 or gap > MAX_SESSION_GAP_SECONDS:
            return False
    return True


def _average_or_unavailable(values, label, value_name="average_seconds"):
    if len(values) < MIN_PATTERN_SAMPLES:
        return {
            value_name: None,
            "sample_count": len(values),
            "available": False,
            "message": (
                f"At least {MIN_PATTERN_SAMPLES} complete observations are needed "
                f"to estimate {label}."
            ),
        }
    return {
        value_name: round(sum(values) / len(values)),
        "sample_count": len(values),
        "available": True,
        "message": None,
    }


def _build_distraction_aggregates(
    activities,
    user_focus_summary=None,
    user_focus_sessions=None,
):
    """Build the Phase 5 response and prediction aggregates in one history pass."""
    activities, quality = _prepare_activities(activities or [])
    usage_records = _non_overlapping_usage_records(activities, quality)
    # Feed the clipped intervals to existing session/daily/prediction
    # aggregators too, so no historical view counts simultaneous records twice.
    activities = usage_records
    quality["activity_records_used"] = len(activities)

    # baseline.py owns the established session boundary and validity rules.
    base_sessions = build_sessions(activities)
    sessions = _attach_session_records(activities, base_sessions)
    distraction_sessions = [
        session for session in sessions if session.get("state") == "distracted"
    ]
    focus_sessions = [
        session for session in sessions if session.get("state") == "focused"
    ]

    app_episode_counts = Counter()
    app_duration_seconds = Counter()
    app_display_names = {}
    switch_counts = []
    focus_switch_counts = []
    distraction_patterns = Counter()
    distraction_pattern_days = defaultdict(set)
    time_buckets = Counter()
    time_bucket_totals = defaultdict(lambda: {
        "focused_seconds": 0,
        "distracted_seconds": 0,
        "observed_days": set(),
        "distraction_episodes": 0,
    })
    prediction_time_buckets = defaultdict(
        lambda: {
            "classified_exposure_seconds": 0,
            "distraction_episodes": 0,
            "observed_days": set(),
            "distraction_days": set(),
        }
    )
    preceding_state_opportunities = defaultdict(
        lambda: {
            "opportunities": 0,
            "distraction_transitions": 0,
            "opportunity_days": set(),
            "distraction_days": set(),
        }
    )
    overall_classified_exposure_seconds = 0
    overall_observed_days = set()

    for index, session in enumerate(sessions):
        if index > 0 and _is_contiguous(sessions, index - 1, index):
            previous_state = sessions[index - 1].get("state", "unknown")
            current_state = session.get("state", "unknown")
            if previous_state in ("focused", "neutral", "distracted"):
                transition = preceding_state_opportunities[previous_state]
                transition_day = _parse_datetime(session.get("start_time"))
                transition["opportunities"] += 1
                if transition_day:
                    transition["opportunity_days"].add(
                        transition_day.date().isoformat()
                    )
                if current_state == "distracted":
                    transition["distraction_transitions"] += 1
                    if transition_day:
                        transition["distraction_days"].add(
                            transition_day.date().isoformat()
                        )

        if session.get("state") != "distracted":
            if session.get("state") == "focused":
                focus_switches = 0
                previous_focus_process = None
                for record in session["records"]:
                    process_key = str(
                        record.get("process") or "Unknown"
                    ).casefold()
                    if (
                        previous_focus_process is not None
                        and process_key != previous_focus_process
                    ):
                        focus_switches += 1
                    previous_focus_process = process_key
                focus_switch_counts.append(focus_switches)
            continue

        processes_in_episode = set()
        previous_process = None
        process_switches = 0

        for record in session["records"]:
            process = str(record.get("process") or "Unknown")
            process_key = process.casefold()
            app_display_names.setdefault(process_key, process)
            app_duration_seconds[process_key] += record["_dna_duration"]
            processes_in_episode.add(process_key)

            if previous_process is not None and process_key != previous_process:
                process_switches += 1
            previous_process = process_key

        for process_key in processes_in_episode:
            app_episode_counts[process_key] += 1

        switch_counts.append(process_switches)
        time_bucket = _time_of_day(session.get("start_time"))
        time_buckets[time_bucket] += 1
        episode_start = _parse_datetime(session.get("start_time"))
        if episode_start:
            prediction_time_buckets[time_bucket]["distraction_episodes"] += 1
            prediction_time_buckets[time_bucket]["distraction_days"].add(
                episode_start.date().isoformat()
            )

        if index > 0 and _is_contiguous(sessions, index - 1, index):
            previous_state = sessions[index - 1].get("state", "unknown")
            distraction_patterns[(previous_state, time_bucket)] += 1
            transition_day = _parse_datetime(session.get("start_time"))
            if transition_day:
                distraction_pattern_days[(previous_state, time_bucket)].add(
                    transition_day.date().isoformat()
                )

    common_patterns = [
        {
            "previous_observed_state": previous_state,
            "time_of_day": time_bucket,
            "episode_count": count,
            "observed_days": len(
                distraction_pattern_days[(previous_state, time_bucket)]
            ),
        }
        for (previous_state, time_bucket), count in sorted(
            distraction_patterns.items(),
            key=lambda item: (-item[1], item[0]),
        )
        if (
            count >= MIN_PATTERN_SAMPLES
            and len(distraction_pattern_days[(previous_state, time_bucket)])
            >= MIN_PATTERN_DAYS
        )
    ][:5]

    observed_apps = [
        {
            "process": app_display_names[process_key],
            "episode_count": app_episode_counts[process_key],
            "duration_seconds": app_duration_seconds[process_key],
        }
        for process_key in sorted(
            app_episode_counts,
            key=lambda key: (-app_duration_seconds[key], -app_episode_counts[key], key),
        )[:5]
    ]
    common_apps = [
        {
            "process": app_display_names[process_key],
            "episode_count": app_episode_counts[process_key],
            "duration_seconds": app_duration_seconds[process_key],
        }
        for process_key in sorted(
            app_episode_counts,
            key=lambda key: (
                -app_episode_counts[key],
                -app_duration_seconds[key],
                key,
            ),
        )
        if app_episode_counts[process_key] >= MIN_PATTERN_SAMPLES
    ]
    common_apps = common_apps[:5]

    distraction_indices = [
        index for index, session in enumerate(sessions)
        if session.get("state") == "distracted"
    ]

    focused_time_between_distractions = []
    for previous_index, current_index in zip(
        distraction_indices,
        distraction_indices[1:],
    ):
        if not _is_contiguous(sessions, previous_index, current_index):
            continue
        focused_seconds = sum(
            int(session.get("duration_seconds") or 0)
            for session in sessions[previous_index + 1:current_index]
            if session.get("state") == "focused"
        )
        focused_time_between_distractions.append(focused_seconds)

    observed_recovery_seconds = []
    gap_break_prefix = [0] * len(sessions)
    distraction_prefix = [0]
    for index, session in enumerate(sessions):
        if index > 0:
            gap = _seconds_between(
                sessions[index - 1].get("end_time"),
                session.get("start_time"),
            )
            gap_break_prefix[index] = gap_break_prefix[index - 1] + int(
                gap is None or gap < 0 or gap > MAX_SESSION_GAP_SECONDS
            )
        distraction_prefix.append(
            distraction_prefix[-1]
            + int(session.get("state") == "distracted")
        )

    next_focus_after = [None] * len(sessions)
    next_focus_index = None
    for index in range(len(sessions) - 1, -1, -1):
        next_focus_after[index] = next_focus_index
        if sessions[index].get("state") == "focused":
            next_focus_index = index

    for distraction_index in distraction_indices:
        focus_index = next_focus_after[distraction_index]
        if focus_index is None:
            continue
        if (
            gap_break_prefix[focus_index]
            - gap_break_prefix[distraction_index]
            > 0
        ):
            continue
        if (
            distraction_prefix[focus_index]
            - distraction_prefix[distraction_index + 1]
            > 0
        ):
            # Several distraction episodes before a return to focus form one
            # unrecovered spell; count recovery only after its last episode.
            continue
        recovery_seconds = _seconds_between(
            sessions[distraction_index].get("end_time"),
            sessions[focus_index].get("start_time"),
        )
        if recovery_seconds is not None and recovery_seconds >= 0:
            observed_recovery_seconds.append(round(recovery_seconds))

    distraction_duration_average = _average_or_unavailable(
        [int(session.get("duration_seconds") or 0) for session in distraction_sessions],
        "average distraction duration",
    )
    time_before_distraction_average = _average_or_unavailable(
        focused_time_between_distractions,
        "observed focused time between distraction episodes",
    )
    recovery_average = _average_or_unavailable(
        observed_recovery_seconds,
        "observed recovery time",
    )
    switch_average = _average_or_unavailable(
        switch_counts,
        "app switches per distraction episode",
        "average_process_switches",
    )
    focus_switch_average = _average_or_unavailable(
        focus_switch_counts,
        "app switches per automatic focus session",
        "average_process_switches_per_focus_session",
    )

    focus_durations = [
        int(session.get("duration_seconds") or 0)
        for session in focus_sessions
    ]
    focus_average = _average_or_unavailable(
        focus_durations,
        "average automatic focus-session duration",
    )
    focus_apps = defaultdict(int)
    for session in focus_sessions:
        for record in session["records"]:
            process = str(record.get("process") or "Unknown")
            focus_apps[process] += record["_dna_duration"]

    top_focus_apps = [
        {"process": process, "focused_seconds": seconds}
        for process, seconds in sorted(
            focus_apps.items(), key=lambda item: (-item[1], item[0].casefold())
        )[:5]
    ]

    daily_totals = defaultdict(lambda: {"focused_seconds": 0, "distracted_seconds": 0})
    first_observed = None
    last_observed = None
    for record in activities:
        date_key = record["_dna_start"].date().isoformat()
        state = record["_dna_state"]
        if state in ("focused", "distracted"):
            key = f"{state}_seconds"
            daily_totals[date_key][key] += record["_dna_duration"]
            bucket = _time_of_day(record["_dna_start"].isoformat())
            prediction_time_buckets[bucket][
                "classified_exposure_seconds"
            ] += record["_dna_duration"]
            prediction_time_buckets[bucket]["observed_days"].add(date_key)
            overall_classified_exposure_seconds += record["_dna_duration"]
            overall_observed_days.add(date_key)
        first_observed = min(first_observed, record["_dna_start"]) if first_observed else record["_dna_start"]
        last_observed = max(last_observed, record["_dna_end"]) if last_observed else record["_dna_end"]

    for record in usage_records:
        state = record["_dna_state"]
        if state not in {"focused", "distracted"}:
            continue
        for bucket, observed_day, segment_seconds in _iter_local_time_segments(
            record["_usage_start"], record["_usage_end"]
        ):
            time_totals = time_bucket_totals[bucket]
            time_totals[f"{state}_seconds"] += segment_seconds
            time_totals["observed_days"].add(observed_day)

    for session in distraction_sessions:
        time_bucket_totals[_time_of_day(session.get("start_time"))][
            "distraction_episodes"
        ] += 1

    application_usage = _build_application_usage(usage_records)
    time_of_day_patterns = _build_time_of_day_patterns(
        time_bucket_totals,
        sum(item["focused_seconds"] for item in time_bucket_totals.values()),
        sum(item["distracted_seconds"] for item in time_bucket_totals.values()),
        set().union(*(
            item["observed_days"] for item in time_bucket_totals.values()
        )) if time_bucket_totals else set(),
    )
    focus_session_comparison = _build_focus_session_comparison(
        usage_records,
        user_focus_sessions,
    )

    daily_rows = []
    for date_key, totals in sorted(daily_totals.items()):
        classified_seconds = totals["focused_seconds"] + totals["distracted_seconds"]
        daily_rows.append({
            "date": date_key,
            **totals,
            "tracked_focus_share": (
                round(totals["focused_seconds"] / classified_seconds, 3)
                if classified_seconds > 0 else None
            ),
        })

    trends_available = len(daily_rows) >= MIN_TREND_DAYS
    history_status = "no_history"
    if quality["activity_records_total"] > 0:
        history_status = "insufficient_history"
        if any((
            distraction_duration_average["available"],
            time_before_distraction_average["available"],
            recovery_average["available"],
            switch_average["available"],
            focus_average["available"],
            trends_available,
        )):
            history_status = "ready"
    manual = user_focus_summary or {}
    completed_manual_count = int(manual.get("completed_count") or 0)
    manual_total = completed_manual_count + int(manual.get("ended_early_count") or 0)

    if quality["activity_records_total"] == 0:
        overall_message = "No history yet. FocusAI will build these insights as activity is recorded."
    elif not activities:
        overall_message = "Stored activity exists, but no completed valid records are available for analysis."
    elif not distraction_sessions:
        overall_message = "Activity history is available, but no valid distraction sessions were observed."
    else:
        overall_message = None

    dna_result = {
        "status": history_status,
        "available": bool(activities),
        "availability_message": overall_message,
        "period": {
            "first_observed_at": first_observed.isoformat(timespec="seconds") if first_observed else None,
            "last_observed_at": last_observed.isoformat(timespec="seconds") if last_observed else None,
        },
        "data_quality": {
            **quality,
            "application_usage_records": len(usage_records),
            "duration_limit_seconds": MAX_ACTIVITY_DURATION_SECONDS,
            "session_gap_limit_seconds": MAX_SESSION_GAP_SECONDS,
            "minimum_personal_pattern_samples": MIN_PATTERN_SAMPLES,
            "minimum_personal_pattern_days": MIN_PATTERN_DAYS,
            "minimum_trend_days": MIN_TREND_DAYS,
        },
        "distraction": {
            "episode_count": len(distraction_sessions),
            "average_duration": distraction_duration_average,
            "observed_focused_time_between_episodes": {
                **time_before_distraction_average,
                "label": "Observed focused time between distraction episodes",
            },
            "common_apps": common_apps,
            "observed_apps": observed_apps,
            "common_patterns": common_patterns,
            "pattern_message": (
                None if common_patterns else
                f"No repeated pattern has at least {MIN_PATTERN_SAMPLES} distraction observations across {MIN_PATTERN_DAYS} days yet."
            ),
            "episodes_by_time_of_day": [
                {"time_of_day": bucket, "episode_count": count}
                for bucket, count in sorted(time_buckets.items())
            ],
        },
        "application_usage": {
            **application_usage,
            "top_application_display_count": min(10, len(application_usage["applications"])),
        },
        "recovery": {
            **recovery_average,
            "label": "Observed recovery time",
            "definition": (
                "Elapsed time from a distraction session ending to the next observed focused session; "
                "sequences with an observation gap over 60 seconds are excluded."
            ),
        },
        "switching": {
            **switch_average,
            "label": "Process changes within each observed distraction session",
            "focus_session_comparison": focus_switch_average,
        },
        "focus": {
            "automatic_session_count": len(focus_sessions),
            "average_duration": focus_average,
            "longest_observed_duration_seconds": max(focus_durations) if focus_durations else None,
            "strongest_observed_apps": top_focus_apps,
            "session_comparison": focus_session_comparison,
            "manual_sessions": {
                "session_count": manual_total,
                "completed_count": completed_manual_count,
                "ended_early_count": int(manual.get("ended_early_count") or 0),
                "average_completed_duration_seconds": (
                    int(manual.get("average_completed_focus_seconds") or 0)
                    if completed_manual_count >= MIN_PATTERN_SAMPLES else None
                ),
                "average_message": (
                    None if completed_manual_count >= MIN_PATTERN_SAMPLES else
                    f"At least {MIN_PATTERN_SAMPLES} completed manual focus sessions are needed for an average."
                ),
            },
        },
        "trends": {
            "available": trends_available,
            "metric": "tracked_focus_share",
            "label": "Tracked focus share (focused time / focused plus distracted time)",
            "observed_days": len(daily_rows),
            "daily": daily_rows[-30:] if trends_available else [],
            "message": (
                None if trends_available else
                f"At least {MIN_TREND_DAYS} days with classified activity are needed for a trend."
            ),
            "date_attribution": "Each activity interval is assigned to the date it started.",
            "time_of_day_patterns": time_of_day_patterns,
        },
    }

    prediction_inputs = {
        "activity_records_total": quality["activity_records_total"],
        "activity_records_used": quality["activity_records_used"],
        "overall": {
            "classified_exposure_seconds": overall_classified_exposure_seconds,
            "distraction_episodes": len(distraction_sessions),
            "observed_days": len(overall_observed_days),
        },
        "time_of_day": {
            bucket: {
                "classified_exposure_seconds": values[
                    "classified_exposure_seconds"
                ],
                "distraction_episodes": values["distraction_episodes"],
                "observed_days": len(values["observed_days"]),
                "distraction_days": len(values["distraction_days"]),
            }
            for bucket, values in sorted(prediction_time_buckets.items())
        },
        "preceding_states": {
            state: {
                "opportunities": values["opportunities"],
                "distraction_transitions": values["distraction_transitions"],
                "opportunity_days": len(values["opportunity_days"]),
                "distraction_days": len(values["distraction_days"]),
            }
            for state, values in sorted(preceding_state_opportunities.items())
        },
        "observed_focused_time_between_episodes": {
            "average_seconds": time_before_distraction_average[
                "average_seconds"
            ],
            "sample_count": time_before_distraction_average["sample_count"],
            "available": time_before_distraction_average["available"],
        },
    }
    return dna_result, prediction_inputs


def build_distraction_dna(
    activities,
    user_focus_summary=None,
    user_focus_sessions=None,
):
    """Build the unchanged, API-safe Phase 5 response."""
    result, _ = _build_distraction_aggregates(
        activities,
        user_focus_summary,
        user_focus_sessions,
    )
    return result


def get_distraction_dna():
    """Return a cached aggregate, refreshing it from persisted history as needed."""
    result, _ = _get_cached_aggregates()
    return result


def get_predictive_inputs():
    """Return cached Phase 6 aggregates without exposing them in the Phase 5 API."""
    _, prediction_inputs = _get_cached_aggregates()
    return prediction_inputs


def invalidate_distraction_dna_cache():
    """Drop derived historical aggregates after an explicit activity deletion."""
    global _cached_result, _cached_prediction_inputs, _cached_at
    with _cache_lock:
        _cached_result = None
        _cached_prediction_inputs = None
        _cached_at = None


def _get_cached_aggregates():
    """Read or refresh both aggregate views from the same Phase 5 cache pass."""
    global _cached_result
    global _cached_prediction_inputs
    global _cached_at

    with _cache_lock:
        current_time = time.monotonic()
        if (
            _cached_result is not None
            and _cached_prediction_inputs is not None
            and _cached_at is not None
        ):
            age = current_time - _cached_at
            if 0 <= age < DISTRACTION_DNA_CACHE_SECONDS:
                return (
                    copy.deepcopy(_cached_result),
                    copy.deepcopy(_cached_prediction_inputs),
                )

        try:
            activities = get_activity_history()
            manual_summary = get_user_focus_summary()
            manual_sessions = get_user_focus_sessions_for_analytics()
            result, prediction_inputs = _build_distraction_aggregates(
                activities,
                manual_summary,
                manual_sessions,
            )
        except Exception:
            # Keep any previous aggregate intact; never turn a read failure
            # into a cached empty-history result or expose database details.
            raise DistractionDnaUnavailableError(
                "Historical data temporarily unavailable."
            ) from None

        _cached_result = copy.deepcopy(result)
        _cached_prediction_inputs = copy.deepcopy(prediction_inputs)
        _cached_at = time.monotonic()
        return (
            copy.deepcopy(_cached_result),
            copy.deepcopy(_cached_prediction_inputs),
        )
