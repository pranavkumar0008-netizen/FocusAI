def calculate_features(
    session_duration,
    idle_seconds,
    keyboard_count,
    mouse_count,
    app_switch_count
):
    # Avoid division by zero
    if session_duration <= 0:
        keyboard_rate = 0
        mouse_rate = 0
        idle_ratio = 0
        switch_rate = 0
    else:
        keyboard_rate = keyboard_count / session_duration
        mouse_rate = mouse_count / session_duration
        idle_ratio = idle_seconds / session_duration
        switch_rate = app_switch_count / session_duration

    return {
        "session_duration": session_duration,
        "idle_seconds": idle_seconds,
        "keyboard_rate": round(keyboard_rate, 2),
        "mouse_rate": round(mouse_rate, 2),
        "idle_ratio": round(idle_ratio, 2),
        "switch_rate": round(switch_rate, 4)
    }