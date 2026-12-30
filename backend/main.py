import copy
import ipaddress
import logging
import os
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS

from features import calculate_features

from monitor import (
    get_latest_active_window,
    start_app_monitoring,
    get_app_switch_count,
    reset_app_switch_tracking,
)

from database import (
    init_database,
    log_activity,
    get_recent_activity,
    get_today_stats,
    get_session_stats,
    get_active_user_session,
    get_recent_user_focus_sessions,
    get_user_focus_summary,
    start_user_session,
    end_user_session,
    save_user_session_deep_focus_metrics,
    get_privacy_preferences,
    update_privacy_preferences,
    cleanup_expired_activity,
    delete_activity_history,
    get_privacy_export_records,
    close_open_activity,
    close_open_activity_at_last_observation,
    close_open_activity_for_idle,
    ACTIVITY_RETENTION_OPTIONS,
    FOCUS_DURATION_OPTIONS,
)

from focus_engine import (
    activity_target,
    classify_activity,
    is_media_activity,
)
from logging_config import configure_logging

from focus_score import calculate_focus_score

from focus_reasoning import generate_focus_reason

from desktop_integration import register_desktop_routes
from device_routes import (
    register_device_routes,
    start_phone_sync_if_enabled,
    stop_phone_sync,
)

from input_tracker import (
    start_input_tracking,
    stop_input_tracking,
    get_input_counts,
    get_idle_seconds,
    start_new_session,
    reset_activity_counts as reset_activity_input_counts,
)

from baseline import calculate_baseline
from behavior_comparison import compare_behavior

from distraction_engine import calculate_distraction_intensity

from behavior_intelligence import (
    analyze_behavior,
    reset_behavior_intelligence,
)

from reasoning_engine import generate_ai_reasoning
from distraction_dna import (
    DistractionDnaUnavailableError,
    get_distraction_dna,
    get_predictive_inputs,
    invalidate_distraction_dna_cache,
)
from predictive_focus import build_predictive_focus
from voice_reasoning import VoiceTextValidationError, analyze_voice_context
from trends import register_trend_routes
from local_speech import register_speech_routes
from voice_evidence import VoiceEvidenceStore
from browser_context import (
    BrowserContextAuthorizationError,
    BrowserContextStore,
    BrowserContextValidationError,
    public_browser_context,
)
from desktop_notifications import (
    RecommendationNotificationDeduplicator,
    notify_recommendation_once,
    shutdown_notifications,
)
from intervention_engine import (
    accept_intervention,
    can_accept_intervention,
    dismiss_intervention,
    finish_focus_tracking,
    get_active_focus_metrics,
    get_intervention,
    get_deep_focus_result,
    acknowledge_deep_focus_result,
    observe_focus_session,
    start_focus_tracking,
    reset_activity_recommendation_state,
)


app = Flask(__name__)
logger = logging.getLogger("focusai")

# Without input for this long the user is treated as away. Watching a video
# legitimately involves no input, so it is allowed much longer.
IDLE_AWAY_SECONDS = 5 * 60
MEDIA_IDLE_AWAY_SECONDS = 45 * 60


def frontend_dist_directory():
    """Return the production React build directory when it has been built."""
    # PyInstaller unpacks bundled files under sys._MEIPASS.
    root = Path(
        getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent.parent
    )
    dist_directory = root / "frontend" / "dist"
    return dist_directory if (dist_directory / "index.html").is_file() else None


FRONTEND_DIST_DIRECTORY = frontend_dist_directory()


def flask_debug_enabled(environ=None):
    """Enable debug only by explicit development opt-in; never in release."""
    settings = os.environ if environ is None else environ
    environment = str(settings.get("FOCUSAI_ENV", "development")).strip().lower()
    if environment != "development":
        return False
    return str(settings.get("FOCUSAI_DEBUG", "")).strip().lower() in {
        "1", "true", "yes", "on"
    }


def _empty_behavior_after_activity_deletion():
    return {
        "process": "Unknown",
        "title": "Hidden after activity deletion",
        "status": "active" if _monitoring_enabled else "paused",
        "updated_at": None,
        "focus_state": "uncertain",
        "focus_score": None,
        "focus_reasons": [],
        "ai_reasoning": {
            "state": "uncertain", "confidence": 0,
            "confidence_level": "low",
            "summary": "Insufficient activity evidence is available.",
            "reasons": [], "signals": {},
        },
        "browser_context": {"available": False},
        "voice_context": {"available": False},
        "distraction_intelligence": {"level": "none", "score": 0, "reasons": []},
        "behavior_intelligence": {
            "level": "none", "signals": 0, "recent_switches": 0, "reasons": []
        },
        "keyboard_count": 0, "mouse_count": 0, "idle_seconds": 0,
        "app_switch_count": 0, "session_duration": 0, "features": {},
    }

_ALLOWED_WEB_ORIGINS = {
    "http://localhost:5173",
    "http://127.0.0.1:5173",
}
if FRONTEND_DIST_DIRECTORY:
    # The production dashboard is served by the API on loopback.
    _ALLOWED_WEB_ORIGINS.add("http://127.0.0.1:5000")
_CHROME_EXTENSION_ORIGIN = re.compile(r"^chrome-extension://[a-p]{32}$")
_ALLOWED_HOSTS = {
    "127.0.0.1:5000", "localhost:5000", "[::1]:5000",
    # Flask's in-process test client uses the bare loopback host by default.
    "127.0.0.1", "localhost", "[::1]",
}
CORS(
    app,
    resources={r"/api/*": {"origins": [
        *_ALLOWED_WEB_ORIGINS,
        _CHROME_EXTENSION_ORIGIN,
    ]}},
)


@app.before_request
def protect_local_api():
    """Limit the local service to loopback and known browser origins.

    This is a browser cross-origin/CSRF safeguard, not API authentication.
    Local non-browser JSON clients without Origin remain supported.
    """
    if request.host.lower() not in _ALLOWED_HOSTS:
        return jsonify({"error": "FocusAI accepts requests only on its local address."}), 403

    try:
        if not ipaddress.ip_address(request.remote_addr or "").is_loopback:
            return jsonify({"error": "FocusAI accepts local requests only."}), 403
    except ValueError:
        return jsonify({"error": "FocusAI accepts local requests only."}), 403

    origin = request.headers.get("Origin")
    is_extension_origin = bool(_CHROME_EXTENSION_ORIGIN.fullmatch(origin or ""))
    origin_allowed = origin in _ALLOWED_WEB_ORIGINS or (
        is_extension_origin and request.path.startswith("/api/browser-context")
    )
    if origin and not origin_allowed:
        return jsonify({"error": "This browser origin is not allowed."}), 403

    # These legacy GET routes finalize expired sessions and/or may notify.
    # The frontend is cross-origin only by port, so require its explicit
    # allowlisted Origin (or a browser same-origin Fetch Metadata signal).
    if request.method == "GET" and request.path in {
        "/api/user-session", "/api/intervention"
    }:
        fetch_site = request.headers.get("Sec-Fetch-Site", "").lower()
        if not origin_allowed and fetch_site != "same-origin":
            return jsonify({"error": "This request requires a trusted local browser origin."}), 403

    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        fetch_site = request.headers.get("Sec-Fetch-Site", "").lower()
        if fetch_site in {"cross-site", "same-site"} and not origin_allowed:
            return jsonify({"error": "Cross-origin state changes are not allowed."}), 403
        if not request.is_json:
            return jsonify({"error": "State-changing requests must use JSON."}), 415
        # The extension still additionally requires its in-memory paired token.


# ============================================================
# BEHAVIORAL SESSION TRACKING
# ============================================================

behavior_session_start = None
behavior_session_state = None

behavior_session_switch_start = 0


# ============================================================
# PERSONAL BASELINE CACHE
# ============================================================

baseline_cache = None

last_baseline_update = 0

BASELINE_REFRESH_SECONDS = 30

baseline_lock = threading.Lock()

# The collector normally refreshes every second; five seconds tolerates
# scheduling delays while rejecting cached behavior after a monitoring stall.
BEHAVIOR_FRESHNESS_SECONDS = 5
voice_evidence_store = VoiceEvidenceStore()
browser_context_store = BrowserContextStore()
notification_deduplicator = RecommendationNotificationDeduplicator()


# ============================================================
# CURRENT BEHAVIOR CACHE
# ============================================================

current_behavior_cache = {

    "process": "Unknown",

    "title": "Unknown",

    "status": "starting",

    "updated_at": None,

    "focus_state": "neutral",

    "focus_score": 50,

    "focus_reasons": [],

    "ai_reasoning": {
        "state": "uncertain",
        "confidence": 0,
        "confidence_level": "low",
        "summary": "FocusAI is analyzing your activity...",
        "reasons": [],
        "signals": {}
    },

    "browser_context": {
        "available": False,
    },

    "distraction_intelligence": {
        "level": "none",
        "score": 0,
        "reasons": []
    },

    "behavior_intelligence": {
        "level": "none",
        "signals": 0,
        "recent_switches": 0,
        "reasons": []
    },

    "keyboard_count": 0,

    "mouse_count": 0,

    "idle_seconds": 0,

    "app_switch_count": 0,

    "session_duration": 0,

    "features": {}

}


current_behavior_lock = threading.Lock()


_services_lock = threading.RLock()
_services_started = False
_services_stop_event = None
_service_threads = []
app_monitor_thread = None
behavior_collector_thread = None
_monitoring_enabled = False
_retention_stop_event = None
_retention_thread = None


def start_app_services():
    """Initialize storage and honor the saved monitoring preference."""
    global _services_started
    global _retention_stop_event, _retention_thread

    with _services_lock:
        if _services_started:
            return False

        init_database()
        preferences = get_privacy_preferences()
        if preferences["monitoring_enabled"]:
            # Recover the last observed boundary before retention maintenance
            # or any new collector can touch the open interval.
            close_open_activity_at_last_observation()
        cleanup_expired_activity(preferences["activity_retention_days"])
        if preferences["monitoring_enabled"]:
            _start_monitoring_workers_locked()
        _retention_stop_event = threading.Event()
        _retention_thread = threading.Thread(
            target=run_retention_maintenance,
            args=(_retention_stop_event,),
            daemon=True,
            name="FocusAIRetentionMaintenance",
        )
        _retention_thread.start()
        _services_started = True
        return True


def run_retention_maintenance(stop_event):
    """Enforce the saved retention period daily, independently of monitoring."""
    while not stop_event.wait(24 * 60 * 60):
        try:
            preferences = get_privacy_preferences()
            deleted = cleanup_expired_activity(
                preferences["activity_retention_days"]
            )
            if deleted:
                invalidate_distraction_dna_cache()
        except Exception:
            logger.exception("Activity retention cleanup failed.")


def _start_monitoring_workers_locked():
    """Start the activity collector pair once; caller holds _services_lock."""
    global _services_stop_event, _service_threads
    global app_monitor_thread, behavior_collector_thread
    global _monitoring_enabled

    if any(worker.is_alive() for worker in _service_threads):
        if _services_stop_event is not None and _services_stop_event.is_set():
            raise RuntimeError("Monitoring workers are still shutting down.")
        _monitoring_enabled = True
        return False

    stop_event = threading.Event()
    workers = [
        threading.Thread(
            target=start_app_monitoring,
            args=(stop_event,),
            daemon=True,
            name="FocusAIAppMonitor",
        ),
        threading.Thread(
            target=start_behavior_collector,
            args=(stop_event,),
            daemon=True,
            name="FocusAIBehaviorCollector",
        ),
    ]
    started_workers = []
    try:
        start_input_tracking()
        for worker in workers:
            worker.start()
            started_workers.append(worker)
    except Exception:
        stop_event.set()
        stop_input_tracking()
        for worker in started_workers:
            worker.join(timeout=2)
        raise

    _services_stop_event = stop_event
    _service_threads = workers
    app_monitor_thread, behavior_collector_thread = workers
    _monitoring_enabled = True
    return True


def _stop_monitoring_workers_locked(join_timeout=5):
    """Stop activity/input collection and close the open interval."""
    global _services_stop_event, _service_threads
    global app_monitor_thread, behavior_collector_thread
    global _monitoring_enabled

    _monitoring_enabled = False
    stop_event = _services_stop_event
    workers = list(_service_threads)
    if stop_event is not None:
        stop_event.set()
    stop_input_tracking()
    for worker in workers:
        if worker.is_alive() and threading.current_thread() is not worker:
            worker.join(timeout=join_timeout)
    still_running = [worker for worker in workers if worker.is_alive()]
    if still_running:
        _service_threads = still_running
        app_monitor_thread = next(
            (worker for worker in still_running if worker.name == "FocusAIAppMonitor"),
            None,
        )
        behavior_collector_thread = next(
            (worker for worker in still_running if worker.name == "FocusAIBehaviorCollector"),
            None,
        )
        _services_stop_event = stop_event
        raise RuntimeError("Monitoring workers have not stopped yet.")
    _services_stop_event = None
    _service_threads = []
    app_monitor_thread = None
    behavior_collector_thread = None
    close_open_activity()
    reset_app_switch_tracking()
    with current_behavior_lock:
        current_behavior_cache["status"] = "paused"


def set_monitoring_enabled(enabled):
    """Persist monitoring consent and apply it without duplicate workers."""
    global _monitoring_enabled
    global behavior_session_start, behavior_session_state
    enabled = bool(enabled)
    with _services_lock:
        preferences = update_privacy_preferences(monitoring_enabled=enabled)
        if not _services_started:
            if enabled:
                try:
                    start_app_services()
                except Exception:
                    update_privacy_preferences(monitoring_enabled=False)
                    _monitoring_enabled = False
                    raise
            else:
                _monitoring_enabled = False
            return preferences
        if enabled:
            try:
                # This path resumes after a user pause in the same process.
                # Normally there is no open row, but recovering safely is
                # idempotent and handles a prior close failure.
                close_open_activity_at_last_observation()
                _start_monitoring_workers_locked()
            except Exception:
                update_privacy_preferences(monitoring_enabled=False)
                _monitoring_enabled = False
                raise
            behavior_session_start = None
            behavior_session_state = None
        elif _monitoring_enabled or _service_threads:
            _stop_monitoring_workers_locked()
            behavior_session_start = None
            behavior_session_state = None
        else:
            stop_input_tracking()
        return preferences


def shutdown_app_services(join_timeout=3):
    """Stop input, monitor, collector, and transient notification workers."""
    global _services_started
    global _services_stop_event, _service_threads
    global app_monitor_thread, behavior_collector_thread, _monitoring_enabled
    global _retention_stop_event, _retention_thread

    with _services_lock:
        shutdown_incomplete = False
        stop_phone_sync()
        try:
            if _service_threads or _monitoring_enabled:
                try:
                    _stop_monitoring_workers_locked(join_timeout=join_timeout)
                except RuntimeError:
                    shutdown_incomplete = True
            else:
                stop_input_tracking()
        finally:
            shutdown_notifications(join_timeout=join_timeout)
        if shutdown_incomplete:
            _services_started = True
            return
        if _retention_stop_event is not None:
            _retention_stop_event.set()
        if (
            _retention_thread
            and _retention_thread.is_alive()
            and threading.current_thread() is not _retention_thread
        ):
            _retention_thread.join(timeout=join_timeout)
        if _retention_thread and _retention_thread.is_alive():
            _services_started = True
            return
        _retention_stop_event = None
        _retention_thread = None
        _services_started = False
        _services_stop_event = None
        _service_threads = []
        app_monitor_thread = None
        behavior_collector_thread = None
        _monitoring_enabled = False


# ============================================================
# GET PERSONAL BASELINE
# ============================================================

def get_cached_baseline():

    global baseline_cache
    global last_baseline_update

    now = time.time()


    # --------------------------------------------------------
    # Refresh baseline periodically
    # --------------------------------------------------------

    if (
        baseline_cache is None
        or
        now - last_baseline_update
        >= BASELINE_REFRESH_SECONDS
    ):

        try:

            new_baseline = calculate_baseline()


            with baseline_lock:

                baseline_cache = new_baseline

                last_baseline_update = now


        except Exception:

            logger.exception("Baseline calculation failed.")


    # --------------------------------------------------------
    # Return a safe copy
    # --------------------------------------------------------

    with baseline_lock:

        if baseline_cache is None:

            return None

        return copy.deepcopy(
            baseline_cache
        )


# ============================================================
# COLLECT CURRENT BEHAVIOR
# ============================================================

def get_live_browser_context(process):
    if str(process or "").lower() != "chrome.exe":
        return {"available": False}
    return public_browser_context(browser_context_store.get())

def persist_deep_focus_result(result):
    """Save only finalized tracker output, once, against its session ID."""
    if not isinstance(result, dict):
        return False
    if result.get("status") not in {"completed", "ended_early"}:
        return False
    session_id = result.get("session_id")
    if session_id is None:
        return False
    return save_user_session_deep_focus_metrics(session_id, result)


def _record_user_away(process, idle_seconds):
    """Stop counting activity while the user is away from the computer."""
    global behavior_session_start, behavior_session_state

    close_open_activity_for_idle(idle_seconds)
    behavior_session_start = None
    behavior_session_state = None
    away = _empty_behavior_after_activity_deletion()
    away.update({
        "process": process,
        "title": "Away from the computer",
        "status": "idle",
        "updated_at": time.time(),
        "idle_seconds": idle_seconds,
    })
    try:
        # Time away is neutral: it is neither focus nor a distraction.
        persist_deep_focus_result(observe_focus_session(
            get_active_user_session(), "neutral", 0, get_app_switch_count(),
        ))
    except Exception:
        logger.exception("Deep Focus measurement update failed.")
    with current_behavior_lock:
        current_behavior_cache.clear()
        current_behavior_cache.update(away)


def collect_current_behavior():

    global behavior_session_start
    global behavior_session_state
    global behavior_session_switch_start


    # --------------------------------------------------------
    # Get latest activity captured by background monitor
    # --------------------------------------------------------

    window = get_latest_active_window()

    if window.get("available", True) is False:
        # A failed Windows foreground lookup is not an observed application
        # or an activity transition. Leave any valid open interval untouched.
        with current_behavior_lock:
            current_behavior_cache["process"] = "Unknown"
            current_behavior_cache["title"] = "Unknown"
            current_behavior_cache["status"] = "unavailable"
            current_behavior_cache["focus_state"] = "uncertain"
            current_behavior_cache["focus_score"] = None
            current_behavior_cache["focus_reasons"] = []
            current_behavior_cache["ai_reasoning"] = {
                "state": "uncertain",
                "confidence": 0,
                "confidence_level": "low",
                "summary": "Current activity could not be observed.",
                "reasons": [],
                "signals": {},
            }
            current_behavior_cache["browser_context"] = {
                "available": False,
            }
            current_behavior_cache["distraction_intelligence"] = {
                "level": "none",
                "score": 0,
                "reasons": [],
            }
            current_behavior_cache["behavior_intelligence"] = {
                "level": "none",
                "signals": 0,
                "reasons": [],
            }
        return


    process = window.get(
        "process",
        "Unknown"
    )


    title = window.get(
        "title",
        "Unknown"
    )

    idle_now = get_idle_seconds()
    away_after = (
        MEDIA_IDLE_AWAY_SECONDS
        if is_media_activity(process, title) else IDLE_AWAY_SECONDS
    )
    if idle_now >= away_after:
        _record_user_away(process, idle_now)
        return

    # Browser context is optional and is only considered while Chrome is the
    # foreground process. Its store retains a normalized domain in memory;
    # reasoning and API output receive classification metadata only.
    browser_context = get_live_browser_context(process)


    # --------------------------------------------------------
    # Classify current activity
    # --------------------------------------------------------

    focus_state = classify_activity(

        process,

        title

    )


    # --------------------------------------------------------
    # Behavior intelligence
    # --------------------------------------------------------

    behavior_intelligence = analyze_behavior(

        process,

        focus_state

    )


    # --------------------------------------------------------
    # Behavioral session
    # --------------------------------------------------------

    now = time.time()


    if (
        behavior_session_start is None
        or
        behavior_session_state != focus_state
    ):

        behavior_session_start = now

        behavior_session_state = focus_state

        behavior_session_switch_start = (
            get_app_switch_count()
        )


        start_new_session(
            focus_state
        )


    # --------------------------------------------------------
    # Session duration
    # --------------------------------------------------------

    session_duration = int(

        now
        -
        behavior_session_start

    )


    if session_duration < 0:

        session_duration = 0


    # --------------------------------------------------------
    # Save activity
    # --------------------------------------------------------

    log_activity(

        process,

        title

    )


    # --------------------------------------------------------
    # Input activity
    # --------------------------------------------------------

    input_counts = get_input_counts()


    # --------------------------------------------------------
    # Idle time
    # --------------------------------------------------------

    idle_seconds = get_idle_seconds()


    # --------------------------------------------------------
    # App switches
    # --------------------------------------------------------

    app_switch_count = (

        get_app_switch_count()

        -
        behavior_session_switch_start

    )


    if app_switch_count < 0:

        app_switch_count = 0


    # --------------------------------------------------------
    # Behavioral features
    # --------------------------------------------------------

    features = calculate_features(

        session_duration=session_duration,

        idle_seconds=idle_seconds,

        keyboard_count=(
            input_counts[
                "session_keyboard_count"
            ]
        ),

        mouse_count=(
            input_counts[
                "session_mouse_count"
            ]
        ),

        app_switch_count=app_switch_count

    )


    # --------------------------------------------------------
    # Focus score
    # --------------------------------------------------------

    focus_score = calculate_focus_score(

        focus_state=focus_state,

        session_duration=session_duration,

        idle_seconds=idle_seconds,

        app_switch_count=app_switch_count

    )


    # --------------------------------------------------------
    # Focus reasoning
    # --------------------------------------------------------

    focus_reasons = generate_focus_reason(

        focus_state=focus_state,

        session_duration=session_duration,

        idle_seconds=idle_seconds,

        app_switch_count=app_switch_count,

        keyboard_count=(
            input_counts[
                "session_keyboard_count"
            ]
        ),

        mouse_count=(
            input_counts[
                "session_mouse_count"
            ]
        )

    )


    # ========================================================
    # PERSONAL BASELINE
    # ========================================================

    baseline = get_cached_baseline()


    # ========================================================
    # DISTRACTION INTELLIGENCE
    # ========================================================

    distraction_intelligence = (
        calculate_distraction_intensity(

            focus_state=focus_state,

            session_duration=session_duration,

            app_switch_count=app_switch_count,

            idle_seconds=idle_seconds,

            baseline=baseline

        )
    )


    # ========================================================
    # DETERMINISTIC AI REASONING
    # ========================================================

    voice_evidence = voice_evidence_store.get()

    try:

        behavior_comparison = compare_behavior(
            current_state=focus_state,
            current_duration=session_duration,
            current_idle_seconds=idle_seconds,
            current_app_switches=app_switch_count,
            baseline=baseline
        )

        active_user_session = get_active_user_session()

        user_focus_summary = (
            get_user_focus_summary()
            if active_user_session
            and active_user_session.get("session_type") == "focus"
            else None
        )

        reasoning_input = {
            "process": process,
            "title": title,
            "status": "active",
            "focus_state": focus_state,
            "focus_score": focus_score,
            "focus_reasons": focus_reasons,
            "distraction_intelligence": distraction_intelligence,
            "behavior_intelligence": behavior_intelligence,
            "keyboard_count": input_counts["keyboard_count"],
            "mouse_count": input_counts["mouse_count"],
            "idle_seconds": idle_seconds,
            "app_switch_count": app_switch_count,
            "session_duration": session_duration,
            "features": features,
            "browser_context": browser_context,
        }

        ai_reasoning = generate_ai_reasoning(
            reasoning_input,
            baseline=baseline,
            behavior_comparison=behavior_comparison,
            user_session=active_user_session,
            user_focus_summary=user_focus_summary,
            voice_evidence=voice_evidence,
        )

    except Exception:

        logger.exception("AI reasoning calculation failed.")

        ai_reasoning = {
            "state": "uncertain",
            "confidence": 0,
            "confidence_level": "low",
            "summary": "FocusAI is analyzing your activity...",
            "reasons": [],
            "signals": {}
        }


    # ========================================================
    # BUILD CURRENT BEHAVIOR
    # ========================================================

    behavior = {

        "process":
            process,

        "title":
            title,

        "status":
            "active",

        "updated_at": time.time(),

        "focus_state":
            focus_state,

        "focus_score":
            focus_score,

        "focus_reasons":
            focus_reasons,

        "ai_reasoning":
            ai_reasoning,

        "voice_context":
            voice_evidence_store.get(),

        "category_target":
            activity_target(process, title),

        "browser_context":
            browser_context,

        "distraction_intelligence":
            distraction_intelligence,

        "behavior_intelligence":
            behavior_intelligence,

        "keyboard_count":
            input_counts[
                "keyboard_count"
            ],

        "mouse_count":
            input_counts[
                "mouse_count"
            ],

        "idle_seconds":
            idle_seconds,

        "app_switch_count":
            app_switch_count,

        "session_duration":
            session_duration,

        "features":
            features

    }

    # Only collector-produced snapshots advance Deep Focus measurements.
    try:
        deep_focus_result = observe_focus_session(
            active_user_session,
            focus_state,
            focus_score,
            get_app_switch_count(),
            now=datetime.fromtimestamp(behavior["updated_at"]),
        )
        persist_deep_focus_result(deep_focus_result)
    except Exception:
        logger.exception("Deep Focus measurement update failed.")


    # ========================================================
    # UPDATE CACHE
    # ========================================================

    with current_behavior_lock:

        current_behavior_cache.clear()

        current_behavior_cache.update(

            copy.deepcopy(
                behavior
            )

        )


# ============================================================
# BACKGROUND BEHAVIOR COLLECTOR
# ============================================================

def start_behavior_collector(stop_event=None):

    stop_event = stop_event or threading.Event()

    while not stop_event.is_set():

        try:
            collect_current_behavior()


        except Exception:

            logger.exception("Behavior collector cycle failed.")


        # ----------------------------------------------------
        # Collect approximately once per second
        # ----------------------------------------------------

        stop_event.wait(1)


# ============================================================
# GET CURRENT BEHAVIOR
# ============================================================

def get_current_behavior():

    # --------------------------------------------------------
    # This function only reads cached behavior.
    # It does NOT check the active window.
    # --------------------------------------------------------

    with current_behavior_lock:

        return copy.deepcopy(

            current_behavior_cache

        )


def is_current_behavior_fresh(behavior, now=None):
    """Validate age using the timestamp written by the behavior collector."""
    if not _monitoring_enabled or (behavior or {}).get("status") != "active":
        return False
    try:
        age = (time.time() if now is None else now) - float(
            (behavior or {}).get("updated_at")
        )
    except (TypeError, ValueError, OverflowError):
        return False
    return 0 <= age <= BEHAVIOR_FRESHNESS_SECONDS


def maybe_send_desktop_notification(recommendation, behavior_is_fresh):
    """Present a new strong recommendation once; the intervention engine owns cooldowns."""
    return notify_recommendation_once(
        recommendation,
        behavior_is_fresh,
        notification_deduplicator,
    )


# ============================================================
# HOME
# ============================================================

@app.route("/")
def home():

    if FRONTEND_DIST_DIRECTORY:
        return send_from_directory(FRONTEND_DIST_DIRECTORY, "index.html")

    return jsonify({

        "app":
            "FocusAI",

        "status":
            "Backend is running"

    })


@app.route("/<path:asset_path>")
def packaged_frontend_asset(asset_path):
    """Serve built frontend files and SPA paths without swallowing API routes."""
    if not FRONTEND_DIST_DIRECTORY:
        return jsonify({"error": "Not found."}), 404
    if asset_path == "favicon.ico":
        asset_path = "favicon.svg"
    if asset_path == "api" or asset_path.startswith("api/"):
        return jsonify({"error": "Not found."}), 404
    requested = FRONTEND_DIST_DIRECTORY / asset_path
    if requested.is_file():
        return send_from_directory(FRONTEND_DIST_DIRECTORY, asset_path)
    if "." in Path(asset_path).name:
        return jsonify({"error": "Not found."}), 404
    return send_from_directory(FRONTEND_DIST_DIRECTORY, "index.html")


# ============================================================
# STATUS
# ============================================================

@app.route("/api/status")
def status():

    return jsonify({

        "status":
            "online",

        "monitoring_enabled":
            _monitoring_enabled,

        "message":
            "FocusAI backend is working"

    })


# ============================================================
# CURRENT ACTIVITY
# ============================================================

@app.route("/api/activity")
def activity():

    # --------------------------------------------------------
    # Read cached behavior.
    #
    # The API request does NOT affect measurement.
    # --------------------------------------------------------

    current_behavior = (
        get_current_behavior()
    )


    # --------------------------------------------------------
    # Today's statistics
    # --------------------------------------------------------

    today_stats = get_today_stats(
        include_current_open=is_current_behavior_fresh(current_behavior)
    )


    # --------------------------------------------------------
    # Session statistics
    # --------------------------------------------------------

    session_stats = (
        get_session_stats()
    )


    # --------------------------------------------------------
    # Return dashboard data
    # --------------------------------------------------------

    if not _monitoring_enabled:
        current_behavior["status"] = "paused"

    return jsonify({

        **current_behavior,

        "today_stats":
            today_stats,

        "session_stats":
            session_stats

    })


# ============================================================
# TODAY'S STATISTICS
# ============================================================

@app.route("/api/today-stats")
def today_stats():
    current_behavior = get_current_behavior()
    return jsonify(get_today_stats(
        include_current_open=is_current_behavior_fresh(current_behavior)
    ))


# ============================================================
# SESSION STATISTICS
# ============================================================

@app.route("/api/sessions")
def sessions():

    return jsonify(

        get_session_stats()

    )


# ============================================================
# USER-CONTROLLED FOCUS AND BREAK SESSIONS
# ============================================================

@app.route("/api/user-session", methods=["GET"])
def user_session():

    active_session = get_active_user_session()
    deep_focus_metrics = (
        get_active_focus_metrics(active_session)
        if active_session
        and active_session.get("session_type") == "focus"
        else None
    )
    deep_focus_result = get_deep_focus_result()

    return jsonify({
        "active_session": active_session,
        "recent_focus_sessions": get_recent_user_focus_sessions(),
        "focus_summary": get_user_focus_summary(),
        "deep_focus_metrics": deep_focus_metrics,
        "deep_focus_result": deep_focus_result,
    })


@app.route("/api/user-session/result/ack", methods=["POST"])
def acknowledge_user_session_result():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("result_id"), str):
        return jsonify({"acknowledged": False, "error": "A result ID is required."}), 400
    acknowledged = acknowledge_deep_focus_result(data["result_id"])
    return jsonify({"acknowledged": acknowledged}), (200 if acknowledged else 404)


@app.route("/api/browser-context/pair", methods=["POST"])
def pair_browser_context_extension():
    """Pair one local Chrome extension without exposing its token to React."""
    try:
        token = browser_context_store.pair(
            request.headers.get("Origin"),
            request.remote_addr,
        )
    except BrowserContextAuthorizationError:
        return jsonify({"paired": False, "error": "Local extension pairing was rejected."}), 403

    return jsonify({"paired": True, "pairing_token": token})


@app.route("/api/browser-context", methods=["GET", "POST"])
def browser_context_api():
    if request.method == "GET":
        current = browser_context_store.get()
        return jsonify({
            "backend": "connected",
            "context_available": bool(current.get("available")),
        })

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"accepted": False, "error": "Invalid browser context request."}), 400

    authorization = request.headers.get("Authorization", "")
    token = authorization[7:] if authorization.startswith("Bearer ") else ""
    if not browser_context_store.authorize(
        request.headers.get("Origin"), token, request.remote_addr
    ):
        return jsonify({"accepted": False, "error": "Local extension authorization failed."}), 401

    if data == {"enabled": False}:
        browser_context_store.clear()
        return jsonify({"accepted": True, "available": False})

    if set(data) != {"browser", "url", "revision"}:
        return jsonify({"accepted": False, "error": "Invalid browser context request."}), 400

    try:
        if type(data.get("revision")) is not int:
            raise BrowserContextValidationError("A current browser context revision is required.")
        result = browser_context_store.update(
            data.get("browser"),
            url=data.get("url"),
            revision=data.get("revision"),
        )
    except BrowserContextValidationError as error:
        return jsonify({"accepted": False, "error": str(error)}), 400

    if result is None:
        return jsonify({"accepted": False, "error": "Stale browser context update."}), 409

    # Do not echo the domain or any part of the supplied URL.
    return jsonify({"accepted": True, "available": True})


@app.route("/api/browser-context/revision", methods=["POST"])
def browser_context_revision_api():
    """Order extension updates and clears without persisting browser data."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or set(data) != {"action"}:
        return jsonify({"accepted": False, "error": "Invalid browser context action."}), 400

    authorization = request.headers.get("Authorization", "")
    token = authorization[7:] if authorization.startswith("Bearer ") else ""
    if not browser_context_store.authorize(
        request.headers.get("Origin"), token, request.remote_addr
    ):
        return jsonify({"accepted": False, "error": "Local extension authorization failed."}), 401

    try:
        revision = browser_context_store.begin_action(data.get("action"))
    except BrowserContextValidationError as error:
        return jsonify({"accepted": False, "error": str(error)}), 400

    response = {"accepted": True}
    if data["action"] == "update":
        response["revision"] = revision
    else:
        response["available"] = False
    return jsonify(response)


def begin_focus_session(duration_minutes):
    """Start a focus timer and its measurements, from the PC or a phone."""
    session = start_user_session("focus", duration_minutes * 60)
    if session is None:
        return None
    behavior = get_current_behavior()
    behavior_fresh = is_current_behavior_fresh(behavior)
    start_focus_tracking(
        session,
        behavior.get("focus_state", "neutral") if behavior_fresh else "neutral",
        behavior.get("focus_score", 0) if behavior_fresh else 0,
        get_app_switch_count(),
        observation_is_fresh=behavior_fresh,
    )
    return session


def end_active_session():
    """End the timer; return (session, measured result) or None."""
    session = end_user_session()
    if session is None:
        return None
    result = None
    if session.get("session_type") == "focus":
        behavior = get_current_behavior()
        behavior_fresh = is_current_behavior_fresh(behavior)
        result = finish_focus_tracking(
            session,
            behavior.get("focus_state", "neutral") if behavior_fresh else "neutral",
            behavior.get("focus_score", 0) if behavior_fresh else 0,
            get_app_switch_count(),
            observation_is_fresh=(behavior_fresh and _monitoring_enabled),
        )
        persist_deep_focus_result(result)
    return session, result


@app.route("/api/user-session/start", methods=["POST"])
def start_focus_session():

    data = request.get_json(silent=True) or {}

    try:
        duration_minutes = int(data.get("duration_minutes", 0))
    except (TypeError, ValueError):
        return jsonify({"error": "Choose a valid focus duration."}), 400

    if duration_minutes not in (25, 45, 60):
        return jsonify({"error": "Focus duration must be 25, 45, or 60 minutes."}), 400

    intervention_id = data.get("intervention_id")
    if intervention_id is not None and not can_accept_intervention(
        intervention_id,
        data.get("intervention_type"),
        "focus",
    ):
        return jsonify({"error": "That intervention is no longer active."}), 409

    session = begin_focus_session(duration_minutes)

    if session is None:
        return jsonify({"error": "A timer is already active."}), 409

    intervention_accepted = False
    if intervention_id is not None:
        intervention_accepted = accept_intervention(
            intervention_id,
            data.get("intervention_type"),
            session,
        )

    return jsonify({
        "session": session,
        "intervention_accepted": intervention_accepted,
    }), 201


@app.route("/api/user-session/break", methods=["POST"])
def start_break_session():

    data = request.get_json(silent=True) or {}
    intervention_id = data.get("intervention_id")
    if intervention_id is not None and not can_accept_intervention(
        intervention_id,
        data.get("intervention_type"),
        "break",
    ):
        return jsonify({"error": "That intervention is no longer active."}), 409

    session = start_user_session("break", 5 * 60)

    if session is None:
        return jsonify({"error": "End the active timer before starting a break."}), 409

    intervention_accepted = False
    if intervention_id is not None:
        intervention_accepted = accept_intervention(
            intervention_id,
            data.get("intervention_type"),
            session,
        )

    return jsonify({
        "session": session,
        "intervention_accepted": intervention_accepted,
    }), 201


@app.route("/api/user-session/end", methods=["POST"])
def finish_user_session():

    ended = end_active_session()
    if ended is None:
        return jsonify({"error": "There is no active timer to end."}), 404
    session, deep_focus_result = ended

    return jsonify({
        "session": session,
        "deep_focus_result": deep_focus_result,
    })


# ============================================================
# ACTIVITY HISTORY
# ============================================================

@app.route("/api/history")
def history():
    # Window titles remain local in SQLite for the existing classifiers, but
    # are not included in the general historical activity API response.
    return jsonify([
        {key: value for key, value in row.items() if key != "window_title"}
        for row in get_recent_activity()
    ])


@app.route("/api/monitoring", methods=["GET", "POST"])
def monitoring():
    if request.method == "GET":
        return jsonify({
            "available": True,
            "monitoring_enabled": _monitoring_enabled,
            "status": "enabled" if _monitoring_enabled else "paused",
        })

    data = request.get_json(silent=True)
    if not isinstance(data, dict) or type(data.get("enabled")) is not bool:
        return jsonify({"error": "Provide enabled as true or false."}), 400
    try:
        set_monitoring_enabled(data["enabled"])
    except RuntimeError:
        return jsonify({
            "available": False,
            "monitoring_enabled": False,
            "status": "stopping",
            "error": "Monitoring is stopping. Try again shortly.",
        }), 503
    except Exception:
        return jsonify({
            "available": False,
            "monitoring_enabled": _monitoring_enabled,
            "status": "unavailable",
            "error": "Monitoring could not be changed. Check local permissions and try again.",
        }), 503
    return jsonify({
        "available": True,
        "monitoring_enabled": _monitoring_enabled,
        "status": "enabled" if _monitoring_enabled else "paused",
    })


@app.route("/api/privacy", methods=["GET", "POST"])
def privacy_settings():
    if request.method == "GET":
        return jsonify({
            "available": True,
            **get_privacy_preferences(),
            "retention_options_days": list(ACTIVITY_RETENTION_OPTIONS),
            "focus_duration_options_minutes": list(FOCUS_DURATION_OPTIONS),
        })

    data = request.get_json(silent=True)
    allowed = {"activity_retention_days", "default_focus_duration_minutes"}
    if not isinstance(data, dict) or not data or set(data) - allowed:
        return jsonify({"error": "Invalid privacy preferences."}), 400
    try:
        values = {}
        if "activity_retention_days" in data:
            value = data["activity_retention_days"]
            if type(value) is not int:
                raise ValueError
            values["activity_retention_days"] = value
        if "default_focus_duration_minutes" in data:
            value = data["default_focus_duration_minutes"]
            if type(value) is not int:
                raise ValueError
            values["default_focus_duration_minutes"] = value
        preferences = update_privacy_preferences(**values)
        if "activity_retention_days" in values:
            deleted = cleanup_expired_activity(values["activity_retention_days"])
            if deleted:
                global baseline_cache, last_baseline_update
                baseline_cache = None
                last_baseline_update = 0
                invalidate_distraction_dna_cache()
    except ValueError:
        return jsonify({"error": "Choose one of the available retention or focus-duration options."}), 400
    return jsonify({
        "available": True,
        **preferences,
        "retention_options_days": list(ACTIVITY_RETENTION_OPTIONS),
        "focus_duration_options_minutes": list(FOCUS_DURATION_OPTIONS),
    })


@app.route("/api/privacy/activity/delete", methods=["POST"])
def delete_activity_data():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or data.get("confirm") is not True:
        return jsonify({"error": "Explicit confirmation is required."}), 400
    deleted = delete_activity_history()
    global baseline_cache, last_baseline_update
    global behavior_session_start, behavior_session_state, behavior_session_switch_start
    baseline_cache = None
    last_baseline_update = 0
    behavior_session_start = None
    behavior_session_state = None
    behavior_session_switch_start = 0
    invalidate_distraction_dna_cache()
    voice_evidence_store.clear()
    browser_context_store.clear()
    reset_app_switch_tracking(reset_count=True)
    reset_behavior_intelligence()
    reset_activity_input_counts()
    reset_activity_recommendation_state()
    with current_behavior_lock:
        current_behavior_cache.clear()
        current_behavior_cache.update(_empty_behavior_after_activity_deletion())
    return jsonify({
        "deleted_activity_records": deleted,
        "user_sessions_preserved": True,
    })


@app.route("/api/privacy/export", methods=["GET"])
def export_privacy_data():
    """Return an explicitly requested, read-only JSON export of stored records."""
    try:
        records = get_privacy_export_records()
    except Exception:
        return jsonify({
            "error": "FocusAI data export is temporarily unavailable."
        }), 503

    exported_at = datetime.now().astimezone().isoformat(timespec="seconds")
    empty = not records["activity_records"] and not records["user_sessions"]
    response = jsonify({
        "format": "focusai-privacy-export",
        "format_version": 1,
        "exported_at": exported_at,
        "empty": empty,
        "data": records,
    })
    filename_timestamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    response.headers["Content-Disposition"] = (
        f'attachment; filename="focusai-data-export-{filename_timestamp}.json"'
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


# ============================================================
# PERSONAL BASELINE
# ============================================================

@app.route("/api/baseline")
def baseline():

    return jsonify(

        get_cached_baseline()

    )


# ============================================================
# CURRENT BEHAVIOR VS PERSONAL BASELINE
# ============================================================

@app.route("/api/behavior-comparison")
def behavior_comparison():

    # --------------------------------------------------------
    # Get current cached behavior
    # --------------------------------------------------------

    current_behavior = (
        get_current_behavior()
    )


    # --------------------------------------------------------
    # Get personal baseline
    # --------------------------------------------------------

    personal_baseline = (
        get_cached_baseline()
    )

    behavior_is_fresh = is_current_behavior_fresh(current_behavior)
    current_data_status = "available"
    if not behavior_is_fresh:
        if (
            not _monitoring_enabled
            or current_behavior.get("status") == "paused"
        ):
            current_data_status = "paused"
            current_behavior["status"] = "paused"
        elif current_behavior.get("status") == "active":
            current_data_status = "stale"
            current_behavior["status"] = "stale"
        else:
            current_data_status = "unavailable"
            current_behavior["status"] = "unavailable"


    # --------------------------------------------------------
    # Compare current behavior with baseline
    # --------------------------------------------------------

    if behavior_is_fresh:
        comparison = compare_behavior(

        current_state=(

            current_behavior[
                "focus_state"
            ]

        ),

        current_duration=(

            current_behavior[
                "session_duration"
            ]

        ),

        current_idle_seconds=(

            current_behavior[
                "idle_seconds"
            ]

        ),

        current_app_switches=(

            current_behavior[
                "app_switch_count"
            ]

        ),

            baseline=personal_baseline

        )
    else:
        comparison = {
            "baseline_available": bool(
                personal_baseline
                and personal_baseline.get("data_available")
            ),
            "focus_session_comparison": "unknown",
            "idle_comparison": "unknown",
            "switch_comparison": "unknown",
            "deviations": [],
            "summary": (
                "Current behavior comparison is unavailable because "
                f"monitoring is {current_data_status}."
            ),
        }

    comparison["current_data_available"] = behavior_is_fresh
    comparison["current_data_status"] = current_data_status


    # --------------------------------------------------------
    # Return comparison
    # --------------------------------------------------------

    return jsonify({

        "current_behavior":
            current_behavior,

        "comparison":
            comparison

    })


# ============================================================
# HISTORICAL DISTRACTION DNA
# ============================================================

@app.route("/api/voice/analyze", methods=["POST"])
def analyze_voice():

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({
            "available": False,
            "error": {
                "code": "invalid_request",
                "message": "Submit a JSON object containing transcript text.",
            },
        }), 400

    try:
        analysis = analyze_voice_context(data.get("text"))
    except VoiceTextValidationError as error:
        return jsonify({
            "available": False,
            "error": {
                "code": "invalid_voice_text",
                "message": str(error),
            },
        }), 400

    voice_evidence_store.update(analysis)

    return jsonify({
        "available": True,
        "analysis": analysis,
    })

@app.route("/api/distraction-dna")
def distraction_dna():

    try:

        return jsonify(
            get_distraction_dna()
        )

    except DistractionDnaUnavailableError:

        return jsonify({
            "status": "unavailable",
            "available": False,
            "error": {
                "code": "historical_data_unavailable",
                "message": "Historical data temporarily unavailable.",
            },
        }), 503


@app.route("/api/predictive-focus")
def predictive_focus():

    try:

        prediction_inputs = get_predictive_inputs()
        current_behavior = get_current_behavior()
        current_state = (
            current_behavior.get("focus_state")
            if _monitoring_enabled
            and is_current_behavior_fresh(current_behavior)
            else None
        )

        return jsonify(
            build_predictive_focus(
                prediction_inputs,
                current_time=datetime.now(),
                current_state=current_state,
            )
        )

    except DistractionDnaUnavailableError:

        return jsonify({
            "available": False,
            "is_prediction": True,
            "state": "insufficient_data",
            "risk_score": None,
            "confidence_level": None,
            "summary": "Historical data is temporarily unavailable, so FocusAI cannot make a prediction right now.",
            "reasons": [],
            "signals": {},
            "history_status": "unavailable",
            "error": {
                "code": "historical_data_unavailable",
                "message": "Historical data temporarily unavailable.",
            },
        }), 503


@app.route("/api/intervention", methods=["GET"])
def intervention():

    current_behavior = get_current_behavior()
    behavior_fresh = is_current_behavior_fresh(current_behavior)
    if not behavior_fresh:
        current_behavior["status"] = "stale"
    current_behavior["voice_context"] = voice_evidence_store.get()
    active_session = get_active_user_session()

    if active_session:
        recommendation = get_intervention(
            current_behavior,
            {},
            active_session=active_session,
        )
        maybe_send_desktop_notification(recommendation, behavior_fresh)
        return jsonify(recommendation)

    try:
        prediction_inputs = get_predictive_inputs()
        predictive_focus = build_predictive_focus(
            prediction_inputs,
            current_time=datetime.now(),
            current_state=(
                current_behavior.get("focus_state")
                if behavior_fresh
                else None
            ),
        )
        recommendation = get_intervention(
            current_behavior,
            predictive_focus,
        )
        maybe_send_desktop_notification(recommendation, behavior_fresh)
        return jsonify(recommendation)

    except DistractionDnaUnavailableError:
        response = get_intervention(
            current_behavior,
            {},
            predictive_unavailable=True,
        )
        if response.get("should_intervene"):
            maybe_send_desktop_notification(response, behavior_fresh)
            return jsonify(response)
        return jsonify({
            **response,
            "available": False,
            "status": "unavailable",
            "message": "Historical prediction data is temporarily unavailable.",
        }), 503


@app.route("/api/intervention/dismiss", methods=["POST"])
def dismiss_current_intervention():

    data = request.get_json(silent=True) or {}
    result = dismiss_intervention(data.get("intervention_id"))
    return jsonify(result), (200 if result["accepted"] else 409)


def refresh_derived_history():
    """Recalculate cached analytics after the user's categories change."""
    global baseline_cache, last_baseline_update
    baseline_cache = None
    last_baseline_update = 0
    invalidate_distraction_dna_cache()


# ============================================================
# START SERVER
# ============================================================

register_trend_routes(app)
register_desktop_routes(app)
register_speech_routes(app)
register_device_routes(
    app,
    on_categories_changed=refresh_derived_history,
    start_focus=begin_focus_session,
    end_focus=end_active_session,
)


if __name__ == "__main__":
    configure_logging()
    if getattr(sys, "frozen", False):
        from waitress import create_server

        try:
            # Bind first so a port conflict cannot start collectors or retention.
            server = create_server(app, host="127.0.0.1", port=5000)
        except OSError:
            print("FocusAI could not bind to 127.0.0.1:5000. Close the app using that port and try again.")
        else:
            services_started = False
            try:
                start_app_services()
                services_started = True
                start_phone_sync_if_enabled()
                print("FocusAI is running locally at http://127.0.0.1:5000")
                print("Open that address in your browser. Close this window to stop FocusAI.")
                server.run()
            except Exception:
                print("FocusAI could not start. Review this window for the startup error.")
                raise
            finally:
                if services_started:
                    shutdown_app_services()
                server.close()
    else:
        start_app_services()
        start_phone_sync_if_enabled()
        try:
            app.run(
                host="127.0.0.1",
                port=5000,
                debug=flask_debug_enabled(),
                use_reloader=False,
            )
        finally:
            shutdown_app_services()
