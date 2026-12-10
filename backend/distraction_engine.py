# ============================================================
# FOCUSAI - PERSONALIZED DISTRACTION ENGINE
# ============================================================


def calculate_distraction_intensity(
    focus_state,
    session_duration,
    app_switch_count,
    idle_seconds,
    baseline=None
):
    """
    Calculates how intense the current distraction is.

    Uses:
    1. Distraction duration compared with personal history
    2. Application switching compared with personal history
    3. Idle behavior
    """

    # ========================================================
    # NOT DISTRACTED
    # ========================================================

    if focus_state != "distracted":

        return {
            "level": "none",
            "score": 0,
            "reasons": []
        }


    score = 0

    reasons = []

    signals = {
        "duration": 0,
        "switching": 0,
        "idle": 0
    }


    # ========================================================
    # SAFETY
    # ========================================================

    session_duration = max(
        0,
        int(session_duration or 0)
    )

    app_switch_count = max(
        0,
        int(app_switch_count or 0)
    )

    idle_seconds = max(
        0,
        int(idle_seconds or 0)
    )


    # ========================================================
    # PERSONAL BASELINE
    # ========================================================

    average_distraction_session = 0

    average_switches_per_minute = 0

    baseline_available = False


    if baseline:

        baseline_available = baseline.get(
            "data_available",
            False
        )

        average_distraction_session = float(
            baseline.get(
                "average_distraction_session",
                0
            ) or 0
        )

        switch_behavior = baseline.get(
            "switch_behavior",
            {}
        )

        average_switches_per_minute = float(
            switch_behavior.get(
                "average_switches_per_minute",
                0
            ) or 0
        )


    # ========================================================
    # SIGNAL 1: DISTRACTION DURATION
    # ========================================================

    if session_duration > 0:

        if average_distraction_session > 0:

            duration_ratio = (
                session_duration /
                average_distraction_session
            )


            # Longer than usual
            if duration_ratio >= 4:

                signals["duration"] = 40

                reasons.append(
                    "This distraction is much longer "
                    "than your usual distraction."
                )


            elif duration_ratio >= 2:

                signals["duration"] = 30

                reasons.append(
                    "This distraction is significantly "
                    "longer than your usual distraction."
                )


            elif duration_ratio >= 1.5:

                signals["duration"] = 18

                reasons.append(
                    "This distraction is lasting longer "
                    "than your usual pattern."
                )


            elif duration_ratio >= 1.2:

                signals["duration"] = 8


        else:

            # No personal history yet.
            # Use a conservative generic signal.

            if session_duration >= 300:

                signals["duration"] = 30

                reasons.append(
                    "You've been on a distracting activity "
                    "for several minutes."
                )

            elif session_duration >= 120:

                signals["duration"] = 20

                reasons.append(
                    "You've remained on the distracting "
                    "activity for more than two minutes."
                )

            elif session_duration >= 60:

                signals["duration"] = 10


    # ========================================================
    # SIGNAL 2: APPLICATION SWITCHING
    # ========================================================

    if session_duration > 0:

        current_switches_per_minute = (
            app_switch_count /
            (session_duration / 60)
        )


        if average_switches_per_minute > 0:

            switch_ratio = (
                current_switches_per_minute /
                average_switches_per_minute
            )


            if switch_ratio >= 3:

                signals["switching"] = 30

                reasons.append(
                    "You're switching applications "
                    "far more frequently than usual."
                )


            elif switch_ratio >= 2:

                signals["switching"] = 20

                reasons.append(
                    "You're switching applications "
                    "more frequently than usual."
                )


            elif switch_ratio >= 1.5:

                signals["switching"] = 10


        else:

            # No historical switching data.

            if app_switch_count >= 10:

                signals["switching"] = 25

                reasons.append(
                    "You've switched applications "
                    "very frequently."
                )

            elif app_switch_count >= 5:

                signals["switching"] = 15

                reasons.append(
                    "You've made several application switches."
                )


    # ========================================================
    # SIGNAL 3: IDLE BEHAVIOR
    # ========================================================

    if session_duration > 0:

        idle_ratio = (
            idle_seconds /
            session_duration
        )


        if idle_ratio >= 0.60:

            signals["idle"] = 20

            reasons.append(
                "A large portion of this distraction "
                "session has been inactive."
            )


        elif idle_ratio >= 0.40:

            signals["idle"] = 12

            reasons.append(
                "You've been inactive for a significant "
                "part of this distraction."
            )


        elif idle_ratio >= 0.25:

            signals["idle"] = 5


    # ========================================================
    # TOTAL SCORE
    # ========================================================

    score = (
        signals["duration"]
        +
        signals["switching"]
        +
        signals["idle"]
    )


    score = min(
        score,
        100
    )


    # ========================================================
    # DISTRACTION LEVEL
    # ========================================================

    if score >= 60:

        level = "high"

    elif score >= 30:

        level = "medium"

    elif score > 0:

        level = "low"

    else:

        level = "low"


    # ========================================================
    # FALLBACK REASON
    # ========================================================

    if not reasons:

        reasons.append(
            "This appears to be a short distraction "
            "with limited warning signals."
        )


    # ========================================================
    # RETURN INTELLIGENCE
    # ========================================================

    return {

        "level":
            level,

        "score":
            score,

        "reasons":
            reasons,

        "signals":
            signals,

        "personal_baseline":
            baseline_available

    }