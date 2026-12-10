import time
import threading

import psutil


# ============================================================
# LATEST ACTIVE WINDOW
# ============================================================

latest_active_window = {
    "title": "Unknown",
    "process": "Unknown",
    "available": False,
}

latest_window_lock = threading.Lock()


# ============================================================
# ACTIVE WINDOW
# ============================================================

def get_active_window():

    try:

        # Keep importing this module safe on non-Windows test hosts. The
        # Windows APIs are loaded only when monitoring is explicitly started.
        import win32gui
        import win32process

        hwnd = win32gui.GetForegroundWindow()

        if not hwnd:

            return {
                "title": "Unknown",
                "process": "Unknown",
                "available": False,
            }


        title = win32gui.GetWindowText(hwnd)


        _, pid = win32process.GetWindowThreadProcessId(
            hwnd
        )


        process = psutil.Process(pid)

        process_name = process.name()


        return {
            "title": title,
            "process": process_name,
            "available": True,
        }


    except Exception:

        return {
            "title": "Unknown",
            "process": "Unknown",
            "available": False,
        }


# ============================================================
# GET LATEST MONITORED WINDOW
# ============================================================

def get_latest_active_window():

    with latest_window_lock:

        return latest_active_window.copy()


# ============================================================
# INTELLIGENT APP SWITCH MONITORING
# ============================================================

last_process = None

candidate_process = None
candidate_start_time = None

app_switch_count = 0


# An application must remain active for this long before
# the switch is considered meaningful.
SWITCH_CONFIRMATION_SECONDS = 3


# ============================================================
# BACKGROUND APP MONITOR
# ============================================================

def start_app_monitoring(stop_event=None):

    global last_process
    global candidate_process
    global candidate_start_time
    global app_switch_count

    global latest_active_window

    stop_event = stop_event or threading.Event()

    while not stop_event.is_set():

        # ----------------------------------------------------
        # Continuously detect the active window
        # ----------------------------------------------------

        window = get_active_window()


        # ----------------------------------------------------
        # Store latest activity
        #
        # This happens continuously in the background.
        # Therefore API requests don't affect what FocusAI
        # thinks the user was doing.
        # ----------------------------------------------------

        with latest_window_lock:

            latest_active_window = window.copy()

        # Failed foreground lookups are not observations and must not
        # participate in activity records or switch detection.
        if not window.get("available", True):
            candidate_process = None
            candidate_start_time = None
            stop_event.wait(1)
            continue


        process = window.get(
            "process",
            "Unknown"
        )


        # ----------------------------------------------------
        # First application observed
        # ----------------------------------------------------

        if last_process is None:

            last_process = process

            candidate_process = None
            candidate_start_time = None

            stop_event.wait(1)

            continue


        # ----------------------------------------------------
        # Same application
        # ----------------------------------------------------

        if process == last_process:

            candidate_process = None
            candidate_start_time = None

            stop_event.wait(1)

            continue


        # ----------------------------------------------------
        # Different application detected
        # ----------------------------------------------------

        if candidate_process != process:

            candidate_process = process

            candidate_start_time = time.time()

            stop_event.wait(1)

            continue


        # ----------------------------------------------------
        # Candidate application is still active
        # ----------------------------------------------------

        if candidate_start_time is not None:

            elapsed = (
                time.time()
                - candidate_start_time
            )


            if elapsed >= SWITCH_CONFIRMATION_SECONDS:

                # Confirm meaningful application switch
                app_switch_count += 1

                last_process = process

                candidate_process = None
                candidate_start_time = None


        stop_event.wait(1)


# ============================================================
# GET APP SWITCH COUNT
# ============================================================

def get_app_switch_count():

    return app_switch_count


def reset_app_switch_tracking(reset_count=False):
    """Avoid counting a switch across an intentional monitoring pause."""
    global last_process, candidate_process, candidate_start_time
    global latest_active_window
    global app_switch_count

    last_process = None
    candidate_process = None
    candidate_start_time = None
    if reset_count:
        app_switch_count = 0
    with latest_window_lock:
        latest_active_window = {
            "title": "Unknown",
            "process": "Unknown",
            "available": False,
        }


# ============================================================
# TEST
# ============================================================

if __name__ == "__main__":
    print({"process": get_active_window().get("process", "Unknown")})
