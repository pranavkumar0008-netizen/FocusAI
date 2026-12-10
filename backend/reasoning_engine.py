from datetime import datetime

from browser_context import (
    BROWSER_CONTEXT_TTL_SECONDS,
    public_browser_context,
)


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _number(value, default=0):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return default


def _reason_category(reason):
    text = (reason or "").lower()

    if "switch" in text or "between " in text:
        return "switching"
    if "interrupt" in text or "return" in text or "recover" in text:
        return "interruption"
    if "inactive" in text or "inactivity" in text or "idle" in text:
        return "idle"
    if "session" in text or "longer" in text or "shorter" in text or "usual" in text:
        return "duration"
    if "interact" in text:
        return "interaction"
    return "activity"


def _manual_session_context(user_session, user_focus_summary):
    session = _mapping(user_session)

    if not session or session.get("status") != "active":
        return {"active": False}

    elapsed_seconds = 0
    try:
        started_at = datetime.fromisoformat(session["started_at"])
        elapsed_seconds = max(
            0,
            int((datetime.now() - started_at).total_seconds())
        )
    except (KeyError, TypeError, ValueError, OverflowError):
        pass

    summary = _mapping(user_focus_summary)

    return {
        "active": True,
        "type": session.get("session_type", "unknown"),
        "planned_duration_seconds": int(
            _number(
                session.get("planned_duration_seconds",
                            session.get("duration_seconds"))
            )
        ),
        "elapsed_seconds": elapsed_seconds,
        "completed_focus_session_count": int(
            _number(summary.get("completed_count"))
        ),
        "average_completed_focus_seconds": int(
            _number(summary.get("average_completed_focus_seconds"))
        ),
    }


def _fresh_browser_context(value, now=None):
    """Accept only a current, structured browser signal from the collector."""
    context = _mapping(value)
    if not context.get("available"):
        return {"available": False}
    if context.get("context_state") not in {
        "productive", "neutral", "potential_distraction", "unknown"
    }:
        return {"available": False}

    try:
        observed_at = datetime.fromisoformat(
            str(context.get("observed_at", "")).replace("Z", "+00:00")
        )
        current = now or datetime.now(observed_at.tzinfo)
        if current.tzinfo is None and observed_at.tzinfo is not None:
            current = current.astimezone(observed_at.tzinfo)
        elif current.tzinfo is not None and observed_at.tzinfo is None:
            observed_at = observed_at.astimezone(current.tzinfo)
        age_seconds = (current - observed_at).total_seconds()
    except (TypeError, ValueError, OverflowError):
        return {"available": False}

    if age_seconds < 0 or age_seconds > BROWSER_CONTEXT_TTL_SECONDS:
        return {"available": False}

    return public_browser_context(context)


def generate_ai_reasoning(
    current_behavior,
    baseline=None,
    behavior_comparison=None,
    user_session=None,
    user_focus_summary=None,
    voice_evidence=None,
    now=None,
):
    """Synthesize existing FocusAI signals without recalculating them."""

    behavior = _mapping(current_behavior)
    baseline = _mapping(baseline)
    comparison = _mapping(behavior_comparison)
    distraction = _mapping(behavior.get("distraction_intelligence"))
    intelligence = _mapping(behavior.get("behavior_intelligence"))
    features = _mapping(behavior.get("features"))
    voice_input = _mapping(voice_evidence)
    browser_context = _fresh_browser_context(
        behavior.get("browser_context"),
        now=now,
    )
    focus_reasons = behavior.get("focus_reasons") or []

    voice_context = {"available": False}
    if (
        voice_input.get("available")
        and voice_input.get("state") in {
            "work_study",
            "personal_social",
            "potential_distraction",
            "uncertain",
        }
    ):
        voice_context = {
            "available": True,
            "state": voice_input["state"],
            "confidence": int(_number(voice_input.get("confidence"))),
            "timestamp": voice_input.get("timestamp"),
        }

    focus_state = behavior.get("focus_state", "neutral")
    process = behavior.get("process", "Unknown") or "Unknown"
    status = behavior.get("status", "active")
    manual_session = _manual_session_context(
        user_session,
        user_focus_summary
    )

    # Application changes are common during normal work (for example, an
    # editor and browser used together). A switch/interruption counter alone
    # is therefore context, not evidence that focus was lost. Require the
    # existing behavior classifier to report repeated transitions into its
    # distracted state before switching history can affect this assessment.
    meaningful_distraction = _mapping(
        intelligence.get("meaningful_distraction")
    )
    has_recent_disruption = (
        intelligence.get("pattern") == "meaningful_distraction"
        and meaningful_distraction.get("detected")
        and _number(meaningful_distraction.get("count")) >= 2
    )
    switching_only_pattern = intelligence.get("pattern") in {
        "repeated_switching",
        "rapid_switching",
        "focus_interruption",
        "possible_interruption",
    }
    switching_without_distraction = (
        switching_only_pattern
        and focus_state != "distracted"
        and not has_recent_disruption
    )

    if status != "active" or focus_state not in {
        "focused", "distracted", "neutral"
    }:
        reasoning_state = "uncertain"
    elif focus_state == "neutral":
        reasoning_state = "uncertain"
    elif focus_state == "distracted":
        reasoning_state = "possible_distraction"
    elif has_recent_disruption:
        reasoning_state = "possible_focus_loss"
    else:
        reasoning_state = "focused"

    # Confidence is evidence strength, not a probability. Related live
    # signals share one allowance so they cannot inflate confidence together.
    classification_points = {
        "focused": 35,
        "distracted": 35,
        "neutral": 10,
    }.get(focus_state, 5)

    distraction_points = {
        "high": 25,
        "medium": 17,
        "low": 8,
    }.get(distraction.get("level"), 0)
    behavior_points = min(
        25,
        round(_number(intelligence.get("confidence")) * 0.25)
    )
    if switching_only_pattern:
        # The behavior score partly reflects the switch count itself. Keep
        # that correlated signal from implying stronger focus evidence.
        behavior_points = min(10, behavior_points)
    interaction_points = 8 if any(
        "interaction has been consistent" in reason.lower()
        for reason in focus_reasons
        if isinstance(reason, str)
    ) else 0
    live_support = max(
        distraction_points,
        behavior_points,
        interaction_points,
    )

    browser_support = 0
    if browser_context.get("available"):
        context_state = browser_context.get("context_state")
        if context_state == "productive" and focus_state == "focused":
            browser_support = 5
        elif (
            context_state == "potential_distraction"
            and reasoning_state == "possible_distraction"
        ):
            browser_support = 8

    history_points = 0
    focus_history_count = int(
        _number(baseline.get("focus_session_count"))
    )
    distraction_history_count = int(
        _number(baseline.get("distraction_session_count"))
    )

    if (
        reasoning_state == "possible_distraction"
        and distraction_history_count >= 3
        and _number(baseline.get("average_distraction_session")) > 0
    ):
        history_points = 15
    elif (
        reasoning_state == "possible_focus_loss"
        and focus_history_count >= 3
        and comparison.get("baseline_available")
    ):
        history_points = 15
    elif (
        reasoning_state == "focused"
        and focus_history_count >= 3
    ):
        history_points = 10

    confidence = min(
        100,
        max(
            0,
            classification_points + live_support + history_points
            + browser_support,
        )
    )
    if reasoning_state == "uncertain":
        confidence = min(confidence, 39)

    confidence_level = (
        "high" if confidence >= 70
        else "medium" if confidence >= 40
        else "low"
    )

    reasons = []
    used_categories = set()

    def add_reason(reason, category=None):
        if not isinstance(reason, str) or not reason.strip():
            return
        reason = reason.strip()
        category = category or _reason_category(reason)
        normalized = reason.casefold()
        if category in used_categories or any(
            existing.casefold() == normalized for existing in reasons
        ):
            return
        used_categories.add(category)
        reasons.append(reason)

    if reasoning_state == "uncertain":
        add_reason(
            "Your current activity is neutral, so FocusAI cannot confidently determine whether you're focused.",
            "classification",
        )
    else:
        # Prefer specific existing engine explanations over generic messages.
        if reasoning_state == "possible_distraction":
            for reason in distraction.get("reasons", []):
                add_reason(reason)

            if not reasons:
                add_reason(
                    "FocusAI's existing classifier currently labels this activity as distracting.",
                    "classification",
                )

        for reason in intelligence.get("reasons", []):
            if (
                switching_without_distraction
                and _reason_category(reason) == "switching"
            ):
                continue
            add_reason(reason)

        if switching_without_distraction and reasoning_state == "focused":
            add_reason(
                "Application switching was observed, but switching alone does not show that your focus was interrupted.",
                "switching",
            )

        for reason in comparison.get("deviations", []):
            add_reason(reason)

        if manual_session.get("active"):
            if manual_session.get("type") == "focus":
                manual_reason = (
                    "A user-started focus timer is active; this is separate from the automatic activity classification."
                )
                average_manual_duration = manual_session.get(
                    "average_completed_focus_seconds", 0
                )
                if (
                    manual_session.get("completed_focus_session_count", 0) >= 3
                    and average_manual_duration > 0
                    and manual_session.get("elapsed_seconds", 0)
                    >= average_manual_duration * 1.2
                ):
                    manual_reason = (
                        "Your user-started focus timer has run longer than your usual completed focus sessions."
                    )
                add_reason(manual_reason, "manual_timer")
            elif manual_session.get("type") == "break":
                add_reason(
                    "A user-started break timer is active; automatic activity monitoring continues independently.",
                    "manual_timer",
                )

        for reason in focus_reasons:
            add_reason(reason)

    # Voice contributes context only. It does not change the computer-derived
    # reasoning state or confidence and is never treated as proof of focus loss.
    if voice_context["available"]:
        voice_state = voice_context["state"]
        if (
            reasoning_state == "possible_distraction"
            and voice_state == "potential_distraction"
        ):
            add_reason(
                "Recent analyzed voice context also contained potentially distracting topic signals.",
                "voice_context",
            )
        elif focus_state == "focused" and voice_state == "work_study":
            add_reason(
                "Recent analyzed voice context also contained work or study signals.",
                "voice_context",
            )
        elif voice_state in {"personal_social", "potential_distraction"}:
            add_reason(
                "Voice topic context alone does not establish that your focus is interrupted.",
                "voice_context",
            )

    if browser_context["available"]:
        browser_state = browser_context.get("context_state")
        category = browser_context.get("category", "unknown")
        if browser_state == "productive" and focus_state == "focused":
            if voice_context["available"] and voice_context.get("state") == "work_study":
                add_reason(
                    "Your current activity is classified as focused, with coding or work-related browser context and recent work/study voice context.",
                    "browser_context",
                )
            else:
                add_reason(
                    f"The browser context is categorized as {category}, which supports—but does not prove—a productive activity context.",
                    "browser_context",
                )
        elif (
            browser_state == "potential_distraction"
            and reasoning_state == "possible_distraction"
        ):
            if (
                voice_context["available"]
                and voice_context.get("state") == "potential_distraction"
            ):
                add_reason(
                    "Current distraction reasoning is supported by social or entertainment browser context and recent potentially distracting voice context.",
                    "browser_context",
                )
            else:
                add_reason(
                    f"Current distraction reasoning is supported by {category} browser context; the domain alone does not establish distraction.",
                    "browser_context",
                )
        elif category == "research":
            add_reason(
                "The browser context is associated with research, but that alone does not show whether it supports your current task.",
                "browser_context",
            )
        elif category == "entertainment":
            add_reason(
                "The browser context is associated with entertainment, but the domain alone is ambiguous about your activity.",
                "browser_context",
            )

    reasons = reasons[:3]

    if reasoning_state == "uncertain":
        summary = reasons[0]
    elif reasoning_state == "possible_distraction":
        summary = (
            "FocusAI classifies the current activity as distracting. "
            "The reasons below show which existing signals support that assessment."
        )
    elif reasoning_state == "possible_focus_loss":
        summary = (
            "Your current activity is classified as focused, while recent behavior signals suggest a possible interruption or loss of focus."
        )
    else:
        summary = (
            "Your current activity is classified as focused. The reasons below summarize the supporting context."
        )

    repeated_switching = _mapping(
        intelligence.get("repeated_switching")
    )
    signals = {
        "activity": {
            "application": process,
            "focus_state": focus_state,
            "window_title_considered": bool(
                behavior.get("title")
                and behavior.get("title") != "Unknown"
            ),
        },
        "focus_score": int(_number(behavior.get("focus_score"))),
        "session_duration_seconds": int(
            _number(behavior.get("session_duration"))
        ),
        "interaction": {
            "idle_seconds": int(_number(behavior.get("idle_seconds"))),
            "keyboard_count": int(_number(behavior.get("keyboard_count"))),
            "mouse_count": int(_number(behavior.get("mouse_count"))),
            "keyboard_rate": _number(features.get("keyboard_rate")),
            "mouse_rate": _number(features.get("mouse_rate")),
        },
        "app_switches": {
            "current_session_count": int(
                _number(behavior.get("app_switch_count"))
            ),
            "recent_transition_count": int(
                _number(intelligence.get("recent_switches"))
            ),
            "repeated_switching": {
                "detected": bool(repeated_switching.get("detected")),
                "count": int(_number(repeated_switching.get("count"))),
                "applications": repeated_switching.get("apps", []),
            },
        },
        "distraction_intensity": {
            "level": distraction.get("level", "none"),
            "score": int(_number(distraction.get("score"))),
            "signals": _mapping(distraction.get("signals")),
        },
        "behavior_intelligence": {
            "level": intelligence.get("level", "none"),
            "pattern": intelligence.get("pattern", "normal"),
            "confidence": int(_number(intelligence.get("confidence"))),
        },
        "personal_baseline": {
            "available": bool(baseline.get("data_available")),
            "total_sessions": int(_number(baseline.get("total_sessions"))),
            "focus_session_count": focus_history_count,
            "distraction_session_count": distraction_history_count,
            "average_focus_session_seconds": int(
                _number(baseline.get("average_focus_session"))
            ),
            "average_distraction_session_seconds": int(
                _number(baseline.get("average_distraction_session"))
            ),
        },
        "behavior_comparison": {
            "baseline_available": bool(
                comparison.get("baseline_available")
            ),
            "focus_session": comparison.get(
                "focus_session_comparison", "unknown"
            ),
            "idle": comparison.get("idle_comparison", "unknown"),
            "switching": comparison.get("switch_comparison", "unknown"),
        },
        "manual_session": manual_session,
        "voice_context": voice_context,
        "browser_context": browser_context,
    }

    return {
        "state": reasoning_state,
        "confidence": confidence,
        "confidence_level": confidence_level,
        "summary": summary,
        "reasons": reasons,
        "signals": signals,
    }
