def compare_behavior(
    current_state,
    current_duration,
    current_idle_seconds,
    current_app_switches,
    baseline
):

    comparison = {
        "baseline_available": False,
        "focus_session_comparison": "unknown",
        "idle_comparison": "unknown",
        "switch_comparison": "unknown",
        "deviations": [],
        "summary": "Not enough personal data yet."
    }

    # ---------------------------------------------------------
    # 1. Check whether a usable baseline exists
    # ---------------------------------------------------------

    if not baseline:
        return comparison

    if not baseline.get("data_available"):
        return comparison

    comparison["baseline_available"] = True

    # ---------------------------------------------------------
    # 2. Focus-session comparison
    # ---------------------------------------------------------

    average_focus_session = baseline.get(
        "average_focus_session",
        0
    )

    if (
        current_state == "focused"
        and current_duration > 0
        and average_focus_session > 0
    ):

        if current_duration >= average_focus_session * 1.5:

            comparison["focus_session_comparison"] = (
                "above_usual"
            )

            comparison["deviations"].append(
                "This focus session is significantly longer "
                "than your usual focus session."
            )

        elif current_duration <= average_focus_session * 0.5:

            comparison["focus_session_comparison"] = (
                "below_usual"
            )

            comparison["deviations"].append(
                "This focus session is shorter than your "
                "usual focus session."
            )

        else:

            comparison["focus_session_comparison"] = (
                "normal"
            )

    # ---------------------------------------------------------
    # 3. App-switch comparison
    # ---------------------------------------------------------

    switch_behavior = baseline.get(
        "switch_behavior",
        {}
    )

    historical_switch_rate = switch_behavior.get(
        "average_switches_per_minute",
        0
    )

    # We can only calculate a current switch rate
    # when the current session has actually started.
    if (
        current_duration > 0
        and historical_switch_rate > 0
    ):

        current_switch_rate = (
            current_app_switches /
            (current_duration / 60)
        )

        if current_switch_rate > (
            historical_switch_rate * 2
        ):

            comparison["switch_comparison"] = "high"

            comparison["deviations"].append(
                "You're switching applications much "
                "more frequently than your usual pattern."
            )

        elif current_switch_rate < (
            historical_switch_rate * 0.5
        ):

            comparison["switch_comparison"] = "low"

        else:

            comparison["switch_comparison"] = "normal"

    # ---------------------------------------------------------
    # 4. Idle comparison
    # ---------------------------------------------------------

    if current_duration > 0:

        idle_ratio = (
            current_idle_seconds /
            current_duration
        )

        if idle_ratio > 0.5:

            comparison["idle_comparison"] = "high"

            comparison["deviations"].append(
                "You've been inactive for a large portion "
                "of the current session."
            )

        elif idle_ratio < 0.15:

            comparison["idle_comparison"] = "low"

        else:

            comparison["idle_comparison"] = "normal"

    # ---------------------------------------------------------
    # 5. Generate summary
    # ---------------------------------------------------------

    deviations = comparison["deviations"]

    if not deviations:

        comparison["summary"] = (
            "Your current behavior is within your usual pattern."
        )

    elif len(deviations) == 1:

        comparison["summary"] = deviations[0]

    else:

        comparison["summary"] = (
            "Your current behavior differs from your usual "
            "pattern in "
            f"{len(deviations)} areas."
        )

    return comparison
