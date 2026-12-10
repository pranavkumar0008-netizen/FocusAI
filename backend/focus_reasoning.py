def generate_focus_reason(
    focus_state,
    session_duration,
    idle_seconds,
    app_switch_count,
    keyboard_count,
    mouse_count
):
    reasons = []

    # Current context
    if focus_state == "focused":
        reasons.append("You're using a work-focused application.")

    elif focus_state == "distracted":
        reasons.append("Your current activity appears distracting.")

    else:
        reasons.append("Your current activity is not clearly focused or distracting.")

    # Session duration
    if session_duration >= 300:
        reasons.append("You've maintained this activity for several minutes.")

    elif session_duration < 60:
        reasons.append("This session has only just started.")

    # Idle behavior
    if session_duration > 0:
        idle_ratio = idle_seconds / session_duration

        if idle_ratio > 0.5:
            reasons.append("You've been inactive for a significant part of the session.")

        elif idle_ratio < 0.1:
            reasons.append("Your interaction has been consistent.")

    # App switching
    if app_switch_count >= 10:
        reasons.append("Frequent application switching may be breaking your concentration.")

    elif app_switch_count <= 2:
        reasons.append("You've made very few application switches.")

    # Input activity
    if keyboard_count > 0 or mouse_count > 0:
        reasons.append("You've been actively interacting with your computer.")

    return reasons