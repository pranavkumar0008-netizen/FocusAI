import time
import threading
from pynput import keyboard, mouse


# ============================================================
# GLOBAL ACTIVITY
# ============================================================

keyboard_count = 0
mouse_count = 0

last_input_time = time.time()


# ============================================================
# CURRENT SESSION ACTIVITY
# ============================================================

session_keyboard_count = 0
session_mouse_count = 0

session_start_time = time.time()

# The activity/session identifier.
# main.py will update this whenever the active app/window changes.
current_session_id = None

_listener_lock = threading.RLock()
_listeners = None


# ============================================================
# KEYBOARD TRACKING
# ============================================================

def on_key_press(key):
    global keyboard_count
    global session_keyboard_count
    global last_input_time

    keyboard_count += 1
    session_keyboard_count += 1

    last_input_time = time.time()


# ============================================================
# MOUSE TRACKING
# ============================================================

last_mouse_x = None
last_mouse_y = None


def on_mouse_move(x, y):
    global last_input_time
    global last_mouse_x
    global last_mouse_y

    if last_mouse_x is None:
        last_mouse_x = x
        last_mouse_y = y
        last_input_time = time.time()
        return

    distance = abs(x - last_mouse_x) + abs(y - last_mouse_y)

    if distance >= 5:
        last_input_time = time.time()

        last_mouse_x = x
        last_mouse_y = y


def on_mouse_click(x, y, button, pressed):
    global mouse_count
    global session_mouse_count
    global last_input_time

    if pressed:
        mouse_count += 1
        session_mouse_count += 1

        last_input_time = time.time()


# ============================================================
# START INPUT TRACKING
# ============================================================

def start_input_tracking():

    global _listeners
    global last_input_time

    with _listener_lock:
        if _listeners and any(listener.is_alive() for listener in _listeners):
            return _listeners

        keyboard_listener = keyboard.Listener(
            on_press=on_key_press
        )

        mouse_listener = mouse.Listener(
            on_move=on_mouse_move,
            on_click=on_mouse_click
        )

        try:
            keyboard_listener.start()
            mouse_listener.start()
        except Exception:
            keyboard_listener.stop()
            if keyboard_listener.is_alive():
                keyboard_listener.join(timeout=1)
            raise

        _listeners = (keyboard_listener, mouse_listener)
        # A monitoring pause is an observation gap, not user idle time.
        last_input_time = time.time()
        return _listeners


def stop_input_tracking(join_timeout=2):

    global _listeners

    with _listener_lock:
        listeners = _listeners
        _listeners = None

    if not listeners:
        return

    for listener in listeners:
        listener.stop()

    for listener in listeners:
        if listener.is_alive() and threading.current_thread() is not listener:
            listener.join(timeout=join_timeout)


# ============================================================
# SESSION MANAGEMENT
# ============================================================

def start_new_session(session_id):

    global session_keyboard_count
    global session_mouse_count
    global session_start_time
    global current_session_id
    global last_input_time

    session_keyboard_count = 0
    session_mouse_count = 0

    session_start_time = time.time()

    current_session_id = session_id

    last_input_time = time.time()


def get_session_duration():

    return int(
        time.time() - session_start_time
    )


# ============================================================
# ACTIVITY COUNTS
# ============================================================

def get_input_counts():

    return {
        "keyboard_count": keyboard_count,
        "mouse_count": mouse_count,

        "session_keyboard_count": session_keyboard_count,
        "session_mouse_count": session_mouse_count,

        "session_duration": get_session_duration()
    }


def reset_activity_counts():
    """Clear lifetime counters derived from automatic activity observations.

    Per-session counters remain intact because user-controlled session
    measurements belong to session history, which activity deletion preserves.
    """
    global keyboard_count, mouse_count
    keyboard_count = 0
    mouse_count = 0


# ============================================================
# IDLE TIME
# ============================================================

def get_idle_seconds():

    return int(
        time.time() - last_input_time
    )
