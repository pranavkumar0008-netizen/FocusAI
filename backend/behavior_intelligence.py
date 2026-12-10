import time


# ============================================================
# STATE
# ============================================================

last_process = None
last_focus_state = None

recent_transitions = []

MAX_TRANSITIONS = 30


# The app/state must remain active for this long before
# we consider the transition meaningful.
MIN_TRANSITION_SECONDS = 3


# A neutral activity shorter than this is usually just
# normal navigation rather than a real interruption.
MIN_INTERRUPTION_SECONDS = 5


# A distracting activity lasting this long is much more
# meaningful.
MEANINGFUL_DISTRACTION_SECONDS = 10


# ============================================================
# CURRENT ACTIVITY TRACKING
# ============================================================

current_activity_start = None

current_process = None
current_focus_state = None


# ============================================================
# FOCUS INTERRUPTION TRACKING
# ============================================================

original_focus_app = None
focus_interruption_start = None
focus_interruption_process = None

completed_interruption_count = 0
completed_recovery_count = 0


def reset_behavior_intelligence():
    """Clear activity-derived in-memory patterns after activity deletion."""
    global last_process, last_focus_state, recent_transitions
    global current_activity_start, current_process, current_focus_state
    global original_focus_app, focus_interruption_start, focus_interruption_process
    global completed_interruption_count, completed_recovery_count

    last_process = None
    last_focus_state = None
    recent_transitions = []
    current_activity_start = None
    current_process = None
    current_focus_state = None
    original_focus_app = None
    focus_interruption_start = None
    focus_interruption_process = None
    completed_interruption_count = 0
    completed_recovery_count = 0


# ============================================================
# UTILITY
# ============================================================

def normalize_process(process):
    if not process:
        return "Unknown"

    return str(process)


def normalize_state(focus_state):
    if not focus_state:
        return "neutral"

    return str(focus_state)


# ============================================================
# RECORD TRANSITION
# ============================================================

def record_transition(process, focus_state):
    global last_process
    global last_focus_state
    global recent_transitions

    global current_activity_start
    global current_process
    global current_focus_state

    global original_focus_app
    global focus_interruption_start
    global focus_interruption_process

    global completed_interruption_count
    global completed_recovery_count

    now = time.time()

    process = normalize_process(process)
    focus_state = normalize_state(focus_state)

    # --------------------------------------------------------
    # FIRST ACTIVITY
    # --------------------------------------------------------

    if last_process is None:

        last_process = process
        last_focus_state = focus_state

        current_process = process
        current_focus_state = focus_state
        current_activity_start = now

        if focus_state == "focused":
            original_focus_app = process

        return

    # --------------------------------------------------------
    # SAME ACTIVITY
    # --------------------------------------------------------

    if (
        process == last_process
        and
        focus_state == last_focus_state
    ):

        return

    # --------------------------------------------------------
    # ACTIVITY CHANGED
    # --------------------------------------------------------

    previous_process = last_process
    previous_state = last_focus_state

    previous_start = (
        current_activity_start
        if current_activity_start is not None
        else now
    )

    previous_duration = max(
        0,
        int(now - previous_start)
    )

    transition = {
        "from_app": previous_process,
        "to_app": process,

        "from_state": previous_state,
        "to_state": focus_state,

        "timestamp": now,

        "duration_seconds": previous_duration
    }

    recent_transitions.append(
        transition
    )

    if len(recent_transitions) > MAX_TRANSITIONS:
        recent_transitions = (
            recent_transitions[-MAX_TRANSITIONS:]
        )

    # --------------------------------------------------------
    # FOCUS INTERRUPTION START
    # --------------------------------------------------------

    if (
        previous_state == "focused"
        and
        focus_state != "focused"
        and
        previous_duration >= MIN_TRANSITION_SECONDS
    ):

        original_focus_app = previous_process

        focus_interruption_start = now

        focus_interruption_process = process

    # --------------------------------------------------------
    # RETURN TO ORIGINAL FOCUS
    # --------------------------------------------------------

    if (
        previous_state != "focused"
        and
        focus_state == "focused"
        and
        original_focus_app is not None
        and
        process == original_focus_app
        and
        focus_interruption_start is not None
    ):

        interruption_duration = max(
            0,
            int(
                now -
                focus_interruption_start
            )
        )

        if (
            interruption_duration
            >= MIN_INTERRUPTION_SECONDS
        ):

            completed_interruption_count += 1
            completed_recovery_count += 1

        focus_interruption_start = None
        focus_interruption_process = None

    # --------------------------------------------------------
    # UPDATE CURRENT ACTIVITY
    # --------------------------------------------------------

    current_process = process
    current_focus_state = focus_state
    current_activity_start = now

    last_process = process
    last_focus_state = focus_state


# ============================================================
# RECENT TRANSITIONS
# ============================================================

def get_recent_transitions(seconds=300):

    now = time.time()

    cutoff = now - seconds

    return [
        transition
        for transition in recent_transitions
        if transition["timestamp"] >= cutoff
    ]


def get_recent_switch_count(seconds=300):

    return len(
        get_recent_transitions(seconds)
    )


# ============================================================
# REPEATED SWITCHING
# ============================================================

def detect_repeated_switching(seconds=180):

    transitions = get_recent_transitions(
        seconds
    )

    if len(transitions) < 4:

        return {
            "detected": False,
            "count": len(transitions),
            "apps": [],
            "message": None
        }

    app_pairs = {}

    for transition in transitions:

        from_app = transition["from_app"]
        to_app = transition["to_app"]

        pair = tuple(
            sorted(
                [
                    from_app,
                    to_app
                ]
            )
        )

        app_pairs[pair] = (
            app_pairs.get(pair, 0)
            + 1
        )

    strongest_pair = None
    strongest_count = 0

    for pair, count in app_pairs.items():

        if count > strongest_count:

            strongest_pair = pair
            strongest_count = count

    # Two transitions are not enough to call
    # something a repeated behavioral pattern.
    if strongest_count < 3:

        return {
            "detected": False,
            "count": len(transitions),
            "apps": [],
            "message": None
        }

    return {
        "detected": True,
        "count": strongest_count,
        "apps": list(strongest_pair),

        "message": (
            f"You've repeatedly switched between "
            f"{strongest_pair[0]} and "
            f"{strongest_pair[1]}."
        )
    }


# ============================================================
# FOCUS INTERRUPTION
# ============================================================

def detect_focus_interruption(
    seconds=300
):

    transitions = get_recent_transitions(
        seconds
    )

    interruptions = []

    for transition in transitions:

        from_state = transition[
            "from_state"
        ]

        to_state = transition[
            "to_state"
        ]

        duration = transition.get(
            "duration_seconds",
            0
        )

        # We only consider a meaningful
        # focused → non-focused transition.
        if (
            from_state == "focused"
            and
            to_state != "focused"
            and
            duration >= MIN_TRANSITION_SECONDS
        ):

            interruptions.append(
                transition
            )

    if not interruptions:

        return {
            "detected": False,
            "count": 0,
            "message": None,
            "app": None,
            "duration": 0
        }

    latest = interruptions[-1]

    return {
        "detected": True,
        "count": len(interruptions),

        "message": (
            "Your focused activity was "
            "interrupted by another activity."
        ),

        "app": latest["to_app"],

        "duration": latest.get(
            "duration_seconds",
            0
        )
    }


# ============================================================
# ACTUAL RECOVERED INTERRUPTION
# ============================================================

def detect_recovered_interruption(
    seconds=300
):

    transitions = get_recent_transitions(
        seconds
    )

    recovered = []

    for index, transition in enumerate(
        transitions
    ):

        if (
            transition["from_state"]
            != "focused"
            and
            transition["to_state"]
            == "focused"
        ):

            current_app = transition[
                "to_app"
            ]

            # Search backwards for the most
            # recent focused → non-focused transition.
            for previous in reversed(
                transitions[:index]
            ):

                if (
                    previous["from_state"]
                    == "focused"
                    and
                    previous["to_state"]
                    != "focused"
                    and
                    previous["from_app"]
                    == current_app
                ):

                    interruption_duration = 0

                    for middle in transitions[
                        transitions.index(
                            previous
                        ):
                        index + 1
                    ]:

                        interruption_duration += (
                            middle.get(
                                "duration_seconds",
                                0
                            )
                        )

                    if (
                        interruption_duration
                        >= MIN_INTERRUPTION_SECONDS
                    ):

                        recovered.append({
                            "original_app":
                                previous[
                                    "from_app"
                                ],

                            "interruption_app":
                                previous[
                                    "to_app"
                                ],

                            "duration":
                                interruption_duration
                        })

                    break

    if not recovered:

        return {
            "detected": False,
            "count": 0,
            "message": None
        }

    latest = recovered[-1]

    return {
        "detected": True,
        "count": len(recovered),

        "message": (
            f"You returned to "
            f"{latest['original_app']} "
            f"after spending "
            f"{latest['duration']} seconds "
            f"away from it."
        )
    }


# ============================================================
# NEUTRAL INTERRUPTION
# ============================================================

def detect_neutral_interruption(
    seconds=300
):

    transitions = get_recent_transitions(
        seconds
    )

    interruptions = []

    for transition in transitions:

        if (
            transition["from_state"]
            == "focused"
            and
            transition["to_state"]
            == "neutral"
            and
            transition.get(
                "duration_seconds",
                0
            )
            >= MIN_INTERRUPTION_SECONDS
        ):

            interruptions.append(
                transition
            )

    if not interruptions:

        return {
            "detected": False,
            "count": 0,
            "message": None
        }

    latest = interruptions[-1]

    return {
        "detected": True,
        "count": len(interruptions),

        "message": (
            "Your focused activity was "
            "interrupted by another activity."
        ),

        "app": latest["to_app"]
    }


# ============================================================
# RAPID SWITCHING
# ============================================================

def detect_rapid_switching(
    seconds=120
):

    transitions = get_recent_transitions(
        seconds
    )

    switch_count = len(transitions)

    # 8+ meaningful transitions in 2 minutes
    # is considered rapid switching.
    if switch_count >= 8:

        return {
            "detected": True,
            "count": switch_count,

            "message": (
                "You've been switching "
                "applications very frequently."
            )
        }

    return {
        "detected": False,
        "count": switch_count,
        "message": None
    }


# ============================================================
# MEANINGFUL DISTRACTION
# ============================================================

def detect_meaningful_distraction(
    seconds=300
):

    transitions = get_recent_transitions(
        seconds
    )

    distractions = []

    for transition in transitions:

        if (
            transition["to_state"]
            == "distracted"
            and
            transition.get(
                "duration_seconds",
                0
            )
            >= MEANINGFUL_DISTRACTION_SECONDS
        ):

            distractions.append(
                transition
            )

    if not distractions:

        return {
            "detected": False,
            "count": 0,
            "message": None
        }

    latest = distractions[-1]

    return {
        "detected": True,
        "count": len(distractions),

        "message": (
            f"You spent "
            f"{latest['duration_seconds']} "
            f"seconds on a distracting activity."
        ),

        "app": latest["to_app"]
    }


# ============================================================
# BEHAVIOR LEVEL
# ============================================================

def determine_behavior_level(
    repeated_switching,
    focus_interruption,
    neutral_interruption,
    rapid_switching,
    meaningful_distraction,
    recovered_interruption
):

    # --------------------------------------------------------
    # ACTUAL DISTRACTION
    # --------------------------------------------------------

    if meaningful_distraction[
        "detected"
    ]:

        if rapid_switching[
            "detected"
        ]:

            return "high"

        return "medium"

    # --------------------------------------------------------
    # FOCUS INTERRUPTION + RAPID SWITCHING
    # --------------------------------------------------------

    if focus_interruption[
        "detected"
    ]:

        if rapid_switching[
            "detected"
        ]:

            return "high"

        return "medium"

    # --------------------------------------------------------
    # RECOVERED INTERRUPTION
    # --------------------------------------------------------

    if recovered_interruption[
        "detected"
    ]:

        return "low"

    # --------------------------------------------------------
    # NEUTRAL INTERRUPTION
    # --------------------------------------------------------

    if neutral_interruption[
        "detected"
    ]:

        if rapid_switching[
            "detected"
        ]:

            return "medium"

        return "low"

    # --------------------------------------------------------
    # RAPID SWITCHING
    # --------------------------------------------------------

    if rapid_switching[
        "detected"
    ]:

        return "low"

    # --------------------------------------------------------
    # REPEATED SWITCHING
    # --------------------------------------------------------

    if repeated_switching[
        "detected"
    ]:

        return "low"

    return "none"


# ============================================================
# BEHAVIOR PATTERN
# ============================================================

def determine_behavior_pattern(
    repeated_switching,
    focus_interruption,
    neutral_interruption,
    rapid_switching,
    meaningful_distraction,
    recovered_interruption
):

    if meaningful_distraction[
        "detected"
    ]:

        return "meaningful_distraction"

    if recovered_interruption[
        "detected"
    ]:

        return "focus_recovered"

    if focus_interruption[
        "detected"
    ]:

        return "focus_interruption"

    if neutral_interruption[
        "detected"
    ]:

        return "possible_interruption"

    if repeated_switching[
        "detected"
    ]:

        return "repeated_switching"

    if rapid_switching[
        "detected"
    ]:

        return "rapid_switching"

    return "normal"


# ============================================================
# CONFIDENCE
# ============================================================

def calculate_confidence(
    repeated_switching,
    focus_interruption,
    neutral_interruption,
    rapid_switching,
    meaningful_distraction,
    recovered_interruption
):

    confidence = 0

    if meaningful_distraction[
        "detected"
    ]:

        confidence += 45

    if focus_interruption[
        "detected"
    ]:

        confidence += 25

    if recovered_interruption[
        "detected"
    ]:

        confidence += 20

    if neutral_interruption[
        "detected"
    ]:

        confidence += 10

    if repeated_switching[
        "detected"
    ]:

        confidence += 10

    if rapid_switching[
        "detected"
    ]:

        confidence += 15

    return min(
        confidence,
        100
    )


# ============================================================
# MAIN ANALYZER
# ============================================================

def analyze_behavior(
    process,
    focus_state
):

    record_transition(
        process,
        focus_state
    )

    repeated_switching = (
        detect_repeated_switching()
    )

    focus_interruption = (
        detect_focus_interruption()
    )

    neutral_interruption = (
        detect_neutral_interruption()
    )

    rapid_switching = (
        detect_rapid_switching()
    )

    meaningful_distraction = (
        detect_meaningful_distraction()
    )

    recovered_interruption = (
        detect_recovered_interruption()
    )

    level = determine_behavior_level(
        repeated_switching,
        focus_interruption,
        neutral_interruption,
        rapid_switching,
        meaningful_distraction,
        recovered_interruption
    )

    pattern = determine_behavior_pattern(
        repeated_switching,
        focus_interruption,
        neutral_interruption,
        rapid_switching,
        meaningful_distraction,
        recovered_interruption
    )

    confidence = calculate_confidence(
        repeated_switching,
        focus_interruption,
        neutral_interruption,
        rapid_switching,
        meaningful_distraction,
        recovered_interruption
    )

    reasons = []

    # --------------------------------------------------------
    # PRIORITIZED REASONS
    # --------------------------------------------------------

    if meaningful_distraction[
        "detected"
    ]:

        reasons.append(
            meaningful_distraction[
                "message"
            ]
        )

    elif recovered_interruption[
        "detected"
    ]:

        reasons.append(
            recovered_interruption[
                "message"
            ]
        )

    elif focus_interruption[
        "detected"
    ]:

        reasons.append(
            focus_interruption[
                "message"
            ]
        )

    elif neutral_interruption[
        "detected"
    ]:

        reasons.append(
            neutral_interruption[
                "message"
            ]
        )

    elif repeated_switching[
        "detected"
    ]:

        reasons.append(
            repeated_switching[
                "message"
            ]
        )

    if rapid_switching[
        "detected"
    ]:

        # Don't duplicate the same idea
        # when already reporting distraction.
        if (
            not meaningful_distraction[
                "detected"
            ]
        ):

            reasons.append(
                rapid_switching[
                    "message"
                ]
            )

    # --------------------------------------------------------
    # NORMAL BEHAVIOR
    # --------------------------------------------------------

    if not reasons:

        reasons = []

    # --------------------------------------------------------
    # RETURN RESULT
    # --------------------------------------------------------

    return {

        "level":
            level,

        "pattern":
            pattern,

        "confidence":
            confidence,

        "signals":
            len(reasons),

        "recent_switches":
            get_recent_switch_count(),

        "repeated_switching":
            repeated_switching,

        "focus_interruption":
            focus_interruption,

        "neutral_interruption":
            neutral_interruption,

        "rapid_switching":
            rapid_switching,

        "meaningful_distraction":
            meaningful_distraction,

        "recovered_interruption":
            recovered_interruption,

        "reasons":
            reasons
    }
