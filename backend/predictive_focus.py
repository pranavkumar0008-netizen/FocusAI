"""Cautious, deterministic predictions from cached historical aggregates."""

from datetime import datetime


TIME_BUCKETS = ("morning", "afternoon", "evening", "night")
VALID_STATES = ("focused", "neutral", "distracted")

MIN_OVERALL_EXPOSURE_SECONDS = 10_800
MIN_OVERALL_DISTRACTION_EPISODES = 5
MIN_OVERALL_OBSERVED_DAYS = 3
MIN_BUCKET_EXPOSURE_SECONDS = 5_400
MIN_BUCKET_OBSERVED_DAYS = 3
MIN_BUCKET_DISTRACTIONS = 3
MIN_BUCKET_DISTRACTION_DAYS = 3
MIN_RATE_RATIO = 1.5
MIN_RATE_DIFFERENCE_PER_HOUR = 0.5

MIN_TRANSITION_OPPORTUNITIES = 12
MIN_TRANSITION_DISTRACTIONS = 3
MIN_TRANSITION_DAYS = 3
MIN_TRANSITION_RATIO = 1.5
MIN_TRANSITION_RATE_DIFFERENCE = 0.15


def _time_bucket(value):
    hour = value.hour
    if 6 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "afternoon"
    if 18 <= hour < 22:
        return "evening"
    return "night"


def _rate(episodes, exposure_seconds):
    if exposure_seconds <= 0:
        return None
    return episodes / (exposure_seconds / 3600)


def _ratio(value, baseline):
    if value is None or baseline is None or baseline <= 0:
        return None
    return value / baseline


def _insufficient(message, history_status, signals=None):
    return {
        "available": False,
        "is_prediction": True,
        "state": "insufficient_data",
        "risk_score": None,
        "confidence_level": None,
        "summary": message,
        "reasons": [],
        "signals": signals or {},
        "history_status": history_status,
        "score_explanation": (
            "No score is shown when the historical evidence thresholds are not met."
        ),
    }


def build_predictive_focus(
    prediction_inputs,
    current_time=None,
    current_state=None,
):
    """Evaluate current context against exposure-adjusted personal history.

    The returned risk_score is a deterministic evidence index, not a probability.
    """
    data = prediction_inputs if isinstance(prediction_inputs, dict) else {}
    now = current_time or datetime.now()
    if not isinstance(now, datetime):
        raise TypeError("current_time must be a datetime")

    if int(data.get("activity_records_total") or 0) == 0:
        return _insufficient(
            "No recorded activity history is available for personalized predictions.",
            "no_history",
        )

    if int(data.get("activity_records_used") or 0) == 0:
        return _insufficient(
            "Stored activity is not sufficient to make a reliable prediction.",
            "insufficient_history",
        )

    overall = data.get("overall") or {}
    overall_exposure = int(overall.get("classified_exposure_seconds") or 0)
    overall_episodes = int(overall.get("distraction_episodes") or 0)
    overall_days = int(overall.get("observed_days") or 0)
    overall_rate = _rate(overall_episodes, overall_exposure)

    if (
        overall_exposure < MIN_OVERALL_EXPOSURE_SECONDS
        or overall_episodes < MIN_OVERALL_DISTRACTION_EPISODES
        or overall_days < MIN_OVERALL_OBSERVED_DAYS
        or overall_rate is None
        or overall_rate <= 0
    ):
        return _insufficient(
            "FocusAI needs more behavioral history before it can make reliable personalized predictions.",
            "insufficient_history",
            {
                "overall_baseline": {
                    "classified_exposure_seconds": overall_exposure,
                    "distraction_episodes": overall_episodes,
                    "observed_days": overall_days,
                    "available": False,
                }
            },
        )

    time_bucket = _time_bucket(now)
    bucket = (data.get("time_of_day") or {}).get(time_bucket) or {}
    bucket_exposure = int(bucket.get("classified_exposure_seconds") or 0)
    bucket_episodes = int(bucket.get("distraction_episodes") or 0)
    bucket_days = int(bucket.get("observed_days") or 0)
    bucket_distraction_days = int(bucket.get("distraction_days") or 0)
    bucket_rate = _rate(bucket_episodes, bucket_exposure)
    bucket_ratio = _ratio(bucket_rate, overall_rate)
    time_available = (
        bucket_exposure >= MIN_BUCKET_EXPOSURE_SECONDS
        and bucket_days >= MIN_BUCKET_OBSERVED_DAYS
        and bucket_episodes >= MIN_BUCKET_DISTRACTIONS
        and bucket_distraction_days >= MIN_BUCKET_DISTRACTION_DAYS
        and bucket_rate is not None
    )
    time_elevated = bool(
        time_available
        and bucket_ratio is not None
        and bucket_ratio >= MIN_RATE_RATIO
        and bucket_rate - overall_rate >= MIN_RATE_DIFFERENCE_PER_HOUR
    )
    time_strong = bool(
        time_elevated
        and bucket_exposure >= MIN_BUCKET_EXPOSURE_SECONDS * 2
        and bucket_episodes >= 8
        and bucket_distraction_days >= 5
        and bucket_ratio >= 2.0
        and bucket_rate - overall_rate >= 1.0
    )

    normalized_state = current_state if current_state in VALID_STATES else None
    transitions = (data.get("preceding_states") or {}).get(
        normalized_state, {}
    ) if normalized_state else {}
    opportunities = int(transitions.get("opportunities") or 0)
    transition_episodes = int(
        transitions.get("distraction_transitions") or 0
    )
    transition_days = int(transitions.get("opportunity_days") or 0)
    transition_distraction_days = int(
        transitions.get("distraction_days") or 0
    )
    all_transitions = data.get("preceding_states") or {}
    total_opportunities = sum(
        int(item.get("opportunities") or 0)
        for item in all_transitions.values()
    )
    total_distraction_transitions = sum(
        int(item.get("distraction_transitions") or 0)
        for item in all_transitions.values()
    )
    overall_transition_rate = (
        total_distraction_transitions / total_opportunities
        if total_opportunities > 0 else None
    )
    transition_rate = (
        transition_episodes / opportunities
        if opportunities > 0 else None
    )
    transition_ratio = _ratio(transition_rate, overall_transition_rate)
    transition_available = bool(
        normalized_state
        and opportunities >= MIN_TRANSITION_OPPORTUNITIES
        and transition_episodes >= MIN_TRANSITION_DISTRACTIONS
        and transition_days >= MIN_TRANSITION_DAYS
        and transition_distraction_days >= MIN_TRANSITION_DAYS
        and overall_transition_rate is not None
        and overall_transition_rate > 0
        and transition_rate is not None
    )
    transition_elevated = bool(
        transition_available
        and transition_ratio is not None
        and transition_ratio >= MIN_TRANSITION_RATIO
        and transition_rate - overall_transition_rate
        >= MIN_TRANSITION_RATE_DIFFERENCE
    )
    transition_strong = bool(
        transition_elevated
        and opportunities >= MIN_TRANSITION_OPPORTUNITIES * 2
        and transition_episodes >= 6
        and transition_distraction_days >= 5
        and transition_ratio >= 2.0
        and transition_rate - overall_transition_rate >= 0.3
    )

    if not time_available and not transition_available:
        return _insufficient(
            "FocusAI needs more behavioral history for this time and current activity context.",
            "insufficient_history",
            {
                "time_of_day": {
                    "bucket": time_bucket,
                    "available": False,
                    "classified_exposure_seconds": bucket_exposure,
                    "observed_days": bucket_days,
                },
                "preceding_state": {
                    "state": normalized_state,
                    "available": False,
                    "opportunities": opportunities,
                },
            },
        )

    signals = {
        "overall_baseline": {
            "distraction_episodes_per_observed_hour": round(overall_rate, 3),
            "classified_exposure_seconds": overall_exposure,
            "distraction_episodes": overall_episodes,
            "observed_days": overall_days,
            "available": True,
        },
        "time_of_day": {
            "bucket": time_bucket,
            "distraction_episodes_per_observed_hour": (
                round(bucket_rate, 3) if bucket_rate is not None else None
            ),
            "overall_rate_ratio": (
                round(bucket_ratio, 3) if bucket_ratio is not None else None
            ),
            "classified_exposure_seconds": bucket_exposure,
            "observed_days": bucket_days,
            "distraction_episodes": bucket_episodes,
            "available": time_available,
            "pattern_suggests_elevated_risk": time_elevated,
            "exposure_definition": (
                "Valid focused and distracted activity duration attributed to the time bucket "
                "where each activity interval started."
            ),
        },
        "preceding_state": {
            "state": normalized_state,
            "distraction_transition_rate": (
                round(transition_rate, 3)
                if transition_rate is not None else None
            ),
            "overall_transition_rate": (
                round(overall_transition_rate, 3)
                if overall_transition_rate is not None else None
            ),
            "overall_rate_ratio": (
                round(transition_ratio, 3)
                if transition_ratio is not None else None
            ),
            "opportunities": opportunities,
            "distraction_transitions": transition_episodes,
            "observed_days": transition_days,
            "available": transition_available,
            "pattern_suggests_elevated_risk": transition_elevated,
            "opportunity_definition": (
                "A pair of adjacent Phase 5 behavioral sessions with no more than a 60-second gap; "
                "the following session is a distraction transition when its state is distracted."
            ),
        },
    }

    typical_focus_time = data.get(
        "observed_focused_time_between_episodes"
    ) or {}
    if typical_focus_time.get("available"):
        signals["historical_focused_time_context"] = {
            "average_seconds": typical_focus_time.get("average_seconds"),
            "sample_count": typical_focus_time.get("sample_count"),
            "available": True,
            "is_active_risk_signal": False,
        }

    standard_signals = [time_elevated, transition_elevated]
    strong_signals = [time_strong, transition_strong]
    elevated_count = sum(standard_signals)
    strong_count = sum(strong_signals)

    # The two predictors share underlying episodes. A second signal adds
    # corroboration but never stacks risk points; only robust evidence within
    # a single signal group can move the state to elevated.
    if strong_count:
        state = "elevated"
        risk_score = 70
        summary = "Historical pattern suggests elevated distraction risk in this context."
    elif elevated_count:
        state = "moderate"
        risk_score = 55
        summary = "Historical pattern suggests some increase in distraction risk in this context."
    else:
        state = "low"
        risk_score = 20
        summary = "Available historical patterns do not suggest elevated distraction risk in this context."

    reasons = []
    if time_elevated:
        reasons.append(
            f"In the {time_bucket}, the observed distraction rate was "
            f"{bucket_ratio:.1f}× your overall rate across "
            f"{bucket_days} observed days. This is a historical association, not a cause."
        )
    if transition_elevated:
        reasons.append(
            f"After {normalized_state} activity, distraction followed "
            f"{transition_episodes} of {opportunities} observed opportunities; "
            "this pattern does not establish a cause."
        )
    if not reasons:
        reasons.append(
            "The current time and available activity context were compared with your historical rates."
        )
    if typical_focus_time.get("available"):
        average_minutes = round(
            int(typical_focus_time.get("average_seconds") or 0) / 60
        )
        reasons.append(
            f"Historically, observed focused time between distraction episodes "
            f"averaged about {average_minutes} minutes across "
            f"{typical_focus_time.get('sample_count')} intervals; this is context, not a countdown."
        )

    evidence_levels = []
    if time_available:
        evidence_levels.append(
            "high" if (
                bucket_exposure >= MIN_BUCKET_EXPOSURE_SECONDS * 4
                and bucket_episodes >= 10
                and bucket_distraction_days >= 8
            ) else "medium" if (
                bucket_exposure >= MIN_BUCKET_EXPOSURE_SECONDS * 2
                and bucket_episodes >= 6
                and bucket_distraction_days >= 5
            ) else "low"
        )
    if transition_available:
        evidence_levels.append(
            "high" if (
                opportunities >= MIN_TRANSITION_OPPORTUNITIES * 3
                and transition_episodes >= 10
                and transition_distraction_days >= 8
            ) else "medium" if (
                opportunities >= MIN_TRANSITION_OPPORTUNITIES * 2
                and transition_episodes >= 6
                and transition_distraction_days >= 5
            ) else "low"
        )
    confidence_level = (
        "high" if evidence_levels and all(level == "high" for level in evidence_levels)
        else "medium" if any(level == "medium" for level in evidence_levels)
        else "low"
    )

    if elevated_count == 2 and strong_count == 0:
        reasons.append(
            "Both historical signals point in the same direction, but they share observations and are not counted as independent proof."
        )

    return {
        "available": True,
        "is_prediction": True,
        "state": state,
        "risk_score": risk_score,
        "confidence_level": confidence_level,
        "summary": summary,
        "reasons": reasons[:3],
        "signals": signals,
        "history_status": "ready",
        "thresholds": {
            "overall_minimum_exposure_seconds": MIN_OVERALL_EXPOSURE_SECONDS,
            "overall_minimum_distraction_episodes": MIN_OVERALL_DISTRACTION_EPISODES,
            "overall_minimum_observed_days": MIN_OVERALL_OBSERVED_DAYS,
            "time_bucket_minimum_exposure_seconds": MIN_BUCKET_EXPOSURE_SECONDS,
            "time_bucket_minimum_observed_days": MIN_BUCKET_OBSERVED_DAYS,
            "time_bucket_minimum_distraction_episodes": MIN_BUCKET_DISTRACTIONS,
            "time_bucket_minimum_distraction_days": MIN_BUCKET_DISTRACTION_DAYS,
            "minimum_rate_ratio": MIN_RATE_RATIO,
            "minimum_time_rate_difference_per_hour": MIN_RATE_DIFFERENCE_PER_HOUR,
            "preceding_state_minimum_opportunities": MIN_TRANSITION_OPPORTUNITIES,
            "preceding_state_minimum_distraction_transitions": MIN_TRANSITION_DISTRACTIONS,
            "preceding_state_minimum_days": MIN_TRANSITION_DAYS,
            "minimum_transition_rate_ratio": MIN_TRANSITION_RATIO,
            "minimum_transition_rate_difference": MIN_TRANSITION_RATE_DIFFERENCE,
        },
        "confidence_explanation": (
            "Confidence reflects the amount and spread of supporting observations, not probability."
        ),
        "score_explanation": (
            "Rule-based evidence index (20 low, 55 moderate, 70 elevated); "
            "it is not a probability or calibrated likelihood. Correlated signals "
            "do not stack risk points."
        ),
    }
