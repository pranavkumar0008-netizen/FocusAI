def calculate_focus_score(
    focus_state,
    session_duration,
    idle_seconds,
    app_switch_count
):
    score = 50

    # Current activity context
    if focus_state == "focused":
        score += 30

    elif focus_state == "distracted":
        score -= 30

    # Reward sustained sessions
    if session_duration >= 300:
        score += 10

    elif session_duration >= 120:
        score += 5

    # Penalize excessive idle time
    if session_duration > 0:
        idle_ratio = idle_seconds / session_duration

        if idle_ratio > 0.5:
            score -= 15

        elif idle_ratio > 0.25:
            score -= 5

    # Penalize excessive app switching
    if app_switch_count >= 10:
        score -= 15

    elif app_switch_count >= 5:
        score -= 5

    # Keep score between 0 and 100
    score = max(0, min(100, score))

    return score
