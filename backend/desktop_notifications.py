"""Windows notification-area output for existing FocusAI recommendations."""

from collections import deque
import os
import threading
import time


NOTIFICATION_TITLE = "FocusAI"
NOTIFICATION_MESSAGE = (
    "FocusAI detected several signs that your attention may be drifting."
)
NOTIFICATION_DISPLAY_SECONDS = 8


class RecommendationNotificationDeduplicator:
    """Prevent repeated delivery of one existing recommendation ID."""

    def __init__(self, history_limit=256):
        self._history_limit = max(1, int(history_limit))
        self._lock = threading.Lock()
        self._ids = set()
        self._order = deque()

    def claim(self, recommendation_id):
        if recommendation_id is None:
            return False
        key = str(recommendation_id)
        with self._lock:
            if key in self._ids:
                return False
            if len(self._order) >= self._history_limit:
                self._ids.discard(self._order.popleft())
            self._order.append(key)
            self._ids.add(key)
            return True


_window_class_lock = threading.Lock()
_window_class_registered = False
_notification_lock = threading.Lock()
_notification_workers = {}


def _display_windows_balloon(stop_event=None):
    """Show one generic Windows notification-area balloon using PyWin32."""
    global _window_class_registered

    if os.name != "nt":
        return

    try:
        import win32api
        import win32con
        import win32gui

        instance = win32api.GetModuleHandle(None)
        class_name = "FocusAITransientNotificationWindow"
        with _window_class_lock:
            if not _window_class_registered:
                window_class = win32gui.WNDCLASS()
                window_class.hInstance = instance
                window_class.lpszClassName = class_name
                window_class.lpfnWndProc = {}
                win32gui.RegisterClass(window_class)
                _window_class_registered = True

        window = win32gui.CreateWindow(
            class_name,
            NOTIFICATION_TITLE,
            0,
            0,
            0,
            0,
            0,
            0,
            0,
            instance,
            None,
        )
        icon = win32gui.LoadIcon(0, win32con.IDI_INFORMATION)
        flags = win32gui.NIF_ICON | win32gui.NIF_TIP | win32gui.NIF_INFO
        notification_data = (
            window,
            0,
            flags,
            0,
            icon,
            NOTIFICATION_TITLE,
            0,
            0,
            NOTIFICATION_MESSAGE,
            NOTIFICATION_DISPLAY_SECONDS * 1000,
            NOTIFICATION_TITLE,
            win32gui.NIIF_INFO,
        )

        try:
            win32gui.Shell_NotifyIcon(win32gui.NIM_ADD, notification_data)
            if stop_event is None:
                time.sleep(NOTIFICATION_DISPLAY_SECONDS)
            else:
                stop_event.wait(NOTIFICATION_DISPLAY_SECONDS)
        finally:
            try:
                win32gui.Shell_NotifyIcon(
                    win32gui.NIM_DELETE,
                    (window, 0),
                )
            finally:
                win32gui.DestroyWindow(window)
    except Exception:
        # Notifications are a best-effort presentation of an existing
        # recommendation; failures must not affect the Flask API or engine.
        return


def show_distraction_notification():
    """Schedule a generic notification without blocking API polling."""
    if os.name != "nt":
        return False
    try:
        stop_event = threading.Event()
        worker = None

        def display_and_forget():
            try:
                _display_windows_balloon(stop_event)
            finally:
                with _notification_lock:
                    _notification_workers.pop(worker, None)

        worker = threading.Thread(
            target=display_and_forget,
            daemon=True,
            name="FocusAIWindowsNotification",
        )
        with _notification_lock:
            _notification_workers[worker] = stop_event
        worker.start()
        return True
    except Exception:
        if worker is not None:
            with _notification_lock:
                _notification_workers.pop(worker, None)
        return False


def shutdown_notifications(join_timeout=2):
    """Signal active transient notification workers and join them briefly."""
    with _notification_lock:
        workers = list(_notification_workers.items())

    for _, stop_event in workers:
        stop_event.set()

    deadline = time.monotonic() + max(0, join_timeout)
    for worker, _ in workers:
        if worker.is_alive() and threading.current_thread() is not worker:
            worker.join(timeout=max(0, deadline - time.monotonic()))


def notify_recommendation_once(
    recommendation,
    behavior_is_fresh,
    deduplicator,
    notify=show_distraction_notification,
):
    """Deliver only new, fresh, already-approved distraction recommendations."""
    if (
        not behavior_is_fresh
        or not isinstance(recommendation, dict)
        or not recommendation.get("should_intervene")
        or recommendation.get("type") not in {"reset", "deep_focus"}
    ):
        return False
    if not deduplicator.claim(recommendation.get("intervention_id")):
        return False
    try:
        return bool(notify())
    except Exception:
        return False
