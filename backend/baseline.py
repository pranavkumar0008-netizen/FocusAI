import sqlite3
from datetime import datetime
from statistics import mean
from database_path import resolve_database_path


# ============================================================
# DATABASE
# ============================================================

def get_connection():

    conn = sqlite3.connect(str(resolve_database_path()))

    conn.row_factory = sqlite3.Row

    return conn


# ============================================================
# ACTIVITY HISTORY
# ============================================================

def get_activity_history():

    conn = get_connection()

    rows = conn.execute("""
        SELECT *
        FROM activity_log
        ORDER BY id ASC
    """).fetchall()

    conn.close()

    return [dict(row) for row in rows]


# ============================================================
# ACTIVITY CLASSIFICATION
# ============================================================

def classify_activity(process, window_title):

    process = (process or "").lower()

    window_title = (
        window_title or ""
    ).lower()


    focused_apps = {

        "code.exe",
        "pycharm64.exe",
        "idea64.exe",
        "devenv.exe",
        "notepad.exe",

    }


    distracting_apps = {

        "chrome.exe",
        "msedge.exe",
        "firefox.exe",
        "opera.exe",

    }


    distracting_keywords = {

        "youtube",
        "instagram",
        "facebook",
        "twitter",
        "x.com",
        "reddit",
        "netflix",
        "twitch",
        "prime video",
        "hotstar",
        "disney+",

    }


    focused_keywords = {

        "github",
        "stackoverflow",
        "stack overflow",
        "google docs",
        "google drive",
        "google sheets",
        "google slides",
        "notion",
        "leetcode",
        "hackerrank",
        "geeksforgeeks",
        "w3schools",
        "kaggle",
        "coursera",
        "udemy",
        "chatgpt",

    }


    # --------------------------------------------------------
    # Focused applications
    # --------------------------------------------------------

    if process in focused_apps:

        return "focused"


    # --------------------------------------------------------
    # Browser activity
    # --------------------------------------------------------

    if process in distracting_apps:

        for keyword in distracting_keywords:

            if keyword in window_title:

                return "distracted"


        for keyword in focused_keywords:

            if keyword in window_title:

                return "focused"


        return "neutral"


    # --------------------------------------------------------
    # Everything else
    # --------------------------------------------------------

    return "neutral"


# ============================================================
# VALID ACTIVITY DURATION
# ============================================================

def get_valid_duration(activity):

    duration = activity.get(
        "duration_seconds",
        0
    )

    try:

        duration = int(duration or 0)

    except Exception:

        return 0


    # Negative durations are invalid
    if duration < 0:

        return 0


    # --------------------------------------------------------
    # Protection against stale / corrupted records
    #
    # A single activity record should not normally represent
    # many hours of continuous activity.
    # --------------------------------------------------------

    MAX_ACTIVITY_DURATION = 600

    if duration > MAX_ACTIVITY_DURATION:

        return 0


    return duration


# ============================================================
# BUILD BEHAVIORAL SESSIONS
# ============================================================

def build_sessions(activities):

    sessions = []

    current_session = None


    for activity in activities:

        duration = get_valid_duration(
            activity
        )


        # Ignore invalid / stale records
        if duration <= 0:

            continue


        state = classify_activity(

            activity.get(
                "process",
                "Unknown"
            ),

            activity.get(
                "window_title",
                ""
            )

        )


        # ----------------------------------------------------
        # First session
        # ----------------------------------------------------

        if current_session is None:

            current_session = {

                "state":
                    state,

                "start_time":
                    activity["start_time"],

                "end_time":
                    activity["end_time"],

                "duration_seconds":
                    duration,

                "records":
                    1,

                "apps":
                    [
                        activity["process"]
                    ]

            }

            continue


        # ----------------------------------------------------
        # Calculate time gap
        # ----------------------------------------------------

        previous_end = (
            current_session["end_time"]
        )


        try:

            previous_end_time = (
                datetime.fromisoformat(
                    previous_end
                )
            )

            current_start_time = (
                datetime.fromisoformat(
                    activity["start_time"]
                )
            )

            gap_seconds = (

                current_start_time
                - previous_end_time

            ).total_seconds()

        except Exception:

            gap_seconds = 0


        state_changed = (

            state
            != current_session["state"]

        )


        # A gap greater than 60 seconds means
        # the previous behavioral session ended.
        long_gap = (
            gap_seconds > 60
        )


        # ----------------------------------------------------
        # Start new session
        # ----------------------------------------------------

        if state_changed or long_gap:

            sessions.append(
                current_session
            )


            current_session = {

                "state":
                    state,

                "start_time":
                    activity["start_time"],

                "end_time":
                    activity["end_time"],

                "duration_seconds":
                    duration,

                "records":
                    1,

                "apps":
                    [
                        activity["process"]
                    ]

            }


        # ----------------------------------------------------
        # Continue existing session
        # ----------------------------------------------------

        else:

            current_session[
                "duration_seconds"
            ] += duration


            current_session[
                "end_time"
            ] = activity[
                "end_time"
            ]


            current_session[
                "records"
            ] += 1


            if activity[
                "process"
            ] not in current_session[
                "apps"
            ]:

                current_session[
                    "apps"
                ].append(
                    activity[
                        "process"
                    ]
                )


    # --------------------------------------------------------
    # Add final session
    # --------------------------------------------------------

    if current_session is not None:

        sessions.append(
            current_session
        )


    return sessions


# ============================================================
# HISTORICAL SWITCH BEHAVIOR
# ============================================================

def calculate_historical_switch_behavior(
    activities
):

    sessions = build_sessions(
        activities
    )


    ignored_processes = {

        "explorer.exe",
        "searchhost.exe",
        "shellexperiencehost.exe",
        "lockapp.exe",
        "startmenuexperiencehost.exe",
        "applicationframehost.exe",
        "textinputhost.exe",
        "runtimebroker.exe",
        "searchapp.exe",
        "unknown",

    }


    total_switches = 0

    max_switches_in_session = 0

    total_duration = 0


    for session in sessions:

        session_start = (
            session["start_time"]
        )

        session_end = (
            session["end_time"]
        )


        try:

            start = datetime.fromisoformat(
                session_start
            )

            end = datetime.fromisoformat(
                session_end
            )

        except Exception:

            continue


        session_activities = []


        for activity in activities:

            try:

                activity_start = (
                    datetime.fromisoformat(
                        activity[
                            "start_time"
                        ]
                    )
                )

            except Exception:

                continue


            if (
                start
                <= activity_start
                <= end
            ):

                duration = get_valid_duration(
                    activity
                )

                if duration > 0:

                    session_activities.append(
                        activity
                    )


        session_switches = 0

        previous_process = None


        for activity in session_activities:

            process = (

                activity.get(
                    "process",
                    "Unknown"
                )
                or "Unknown"

            ).lower()


            if process in ignored_processes:

                continue


            if previous_process is not None:

                if process != previous_process:

                    session_switches += 1


            previous_process = process


        total_switches += (
            session_switches
        )


        max_switches_in_session = max(

            max_switches_in_session,

            session_switches

        )


        duration = (
            session[
                "duration_seconds"
            ]
            or 0
        )


        total_duration += duration


    total_sessions = len(
        sessions
    )


    total_minutes = (
        total_duration / 60
    )


    average_switches_per_session = (

        total_switches
        / total_sessions

        if total_sessions > 0

        else 0

    )


    average_switches_per_minute = (

        total_switches
        / total_minutes

        if total_minutes > 0

        else 0

    )


    return {

        "total_switches":
            total_switches,

        "average_switches_per_session":
            round(
                average_switches_per_session,
                2
            ),

        "average_switches_per_minute":
            round(
                average_switches_per_minute,
                4
            ),

        "max_switches_in_session":
            max_switches_in_session

    }


# ============================================================
# PERSONAL BASELINE
# ============================================================

def _empty_baseline(activity_records=0):
    """Return the established unavailable shape without claiming observations."""
    return {
        "data_available": False,
        "activity_records": activity_records,
        "total_sessions": 0,
        "focus_session_count": 0,
        "distraction_session_count": 0,
        "neutral_session_count": 0,
        "total_focus_time": 0,
        "total_distraction_time": 0,
        "average_focus_session": 0,
        "average_distraction_session": 0,
        "average_neutral_session": 0,
        "longest_focus_session": None,
        "longest_distraction_session": None,
        "focused_apps": {},
        "distracting_apps": {},
        "switch_behavior": {
            "total_switches": 0,
            "average_switches_per_session": 0,
            "average_switches_per_minute": 0,
            "max_switches_in_session": 0,
        },
    }


def calculate_baseline():

    activities = (
        get_activity_history()
    )


    if not activities:
        return _empty_baseline()


    sessions = build_sessions(
        activities
    )

    # Raw rows can exist while every row is excluded by the established
    # duration/session validity rules. They do not form a usable baseline.
    if not sessions:
        return _empty_baseline(activity_records=len(activities))


    focus_sessions = [

        session

        for session in sessions

        if session["state"]
        == "focused"

    ]


    distraction_sessions = [

        session

        for session in sessions

        if session["state"]
        == "distracted"

    ]


    neutral_sessions = [

        session

        for session in sessions

        if session["state"]
        == "neutral"

    ]


    total_focus_time = sum(

        session[
            "duration_seconds"
        ]

        for session in focus_sessions

    )


    total_distraction_time = sum(

        session[
            "duration_seconds"
        ]

        for session in distraction_sessions

    )


    average_focus_session = (

        mean(

            session[
                "duration_seconds"
            ]

            for session in focus_sessions

        )

        if focus_sessions

        else 0

    )


    average_distraction_session = (

        mean(

            session[
                "duration_seconds"
            ]

            for session in distraction_sessions

        )

        if distraction_sessions

        else 0

    )


    average_neutral_session = (

        mean(

            session[
                "duration_seconds"
            ]

            for session in neutral_sessions

        )

        if neutral_sessions

        else 0

    )


    longest_focus_session = max(

        focus_sessions,

        key=lambda session:
            session[
                "duration_seconds"
            ],

        default=None

    )


    longest_distraction_session = max(

        distraction_sessions,

        key=lambda session:
            session[
                "duration_seconds"
            ],

        default=None

    )


    focused_apps = {}

    distracting_apps = {}


    for activity in activities:

        duration = get_valid_duration(
            activity
        )


        if duration <= 0:

            continue


        state = classify_activity(

            activity.get(
                "process",
                "Unknown"
            ),

            activity.get(
                "window_title",
                ""
            )

        )


        process = activity.get(
            "process",
            "Unknown"
        )


        if state == "focused":

            focused_apps[
                process
            ] = (

                focused_apps.get(
                    process,
                    0
                )

                + duration

            )


        elif state == "distracted":

            distracting_apps[
                process
            ] = (

                distracting_apps.get(
                    process,
                    0
                )

                + duration

            )


    switch_behavior = (

        calculate_historical_switch_behavior(
            activities
        )

    )


    return {

        "data_available":
            True,

        "activity_records":
            len(activities),

        "total_sessions":
            len(sessions),

        "focus_session_count":
            len(focus_sessions),

        "distraction_session_count":
            len(distraction_sessions),

        "neutral_session_count":
            len(neutral_sessions),

        "total_focus_time":
            int(
                total_focus_time
            ),

        "total_distraction_time":
            int(
                total_distraction_time
            ),

        "average_focus_session":
            round(
                average_focus_session,
                2
            ),

        "average_distraction_session":
            round(
                average_distraction_session,
                2
            ),

        "average_neutral_session":
            round(
                average_neutral_session,
                2
            ),

        "longest_focus_session":
            longest_focus_session,

        "longest_distraction_session":
            longest_distraction_session,

        "focused_apps":
            focused_apps,

        "distracting_apps":
            distracting_apps,

        "switch_behavior":
            switch_behavior

    }


# ============================================================
# TEST
# ============================================================

if __name__ == "__main__":

    baseline = calculate_baseline()

    print(baseline)
