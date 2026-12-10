"""Deterministic, user-controlled interventions and Deep Focus metrics."""

from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta
import math
import threading
import time


RECOMMENDATION_TTL_SECONDS = 8 * 60
IGNORED_COOLDOWN_SECONDS = 20 * 60
DISMISSED_COOLDOWN_SECONDS = 45 * 60
ACCEPTED_COOLDOWN_SECONDS = 10 * 60
SUSTAINED_MANUAL_FOCUS_SECONDS = 25 * 60
SUSTAINED_AUTOMATIC_FOCUS_SECONDS = 60 * 60
MAX_SAMPLE_GAP_SECONDS = 3.5


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _timestamp(value):
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _number(value, default=0):
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError, OverflowError):
        return default


def _finite_number(value):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _deep_focus_reason(prediction, switching_supported, interruption_supported):
    """Use only structured aggregate evidence; never include private text."""
    signals = _mapping(prediction.get("signals"))
    time_signal = _mapping(signals.get("time_of_day"))
    preceding_signal = _mapping(signals.get("preceding_state"))
    historical_reason = None

    bucket = time_signal.get("bucket")
    bucket_rate = _finite_number(
        time_signal.get("distraction_episodes_per_observed_hour")
    )
    overall_rate = _finite_number(
        _mapping(signals.get("overall_baseline")).get(
            "distraction_episodes_per_observed_hour"
        )
    )
    days = _number(time_signal.get("observed_days"))
    if (
        time_signal.get("available")
        and time_signal.get("pattern_suggests_elevated_risk")
        and bucket in {"morning", "afternoon", "evening", "night"}
        and bucket_rate is not None
        and overall_rate is not None
        and bucket_rate >= 0
        and overall_rate > 0
        and days > 0
    ):
        historical_reason = (
            f"Historically, the observed distraction rate in the {bucket} "
            f"was {bucket_rate:.1f} per observed hour versus "
            f"{overall_rate:.1f} overall across {days} observed days; "
            "this is an association, not a cause."
        )

    preceding_state = preceding_signal.get("state")
    opportunities = _number(preceding_signal.get("opportunities"))
    transitions = _number(
        preceding_signal.get("distraction_transitions")
    )
    if (
        historical_reason is None
        and preceding_signal.get("available")
        and preceding_signal.get("pattern_suggests_elevated_risk")
        and preceding_state in {"focused", "neutral", "distracted"}
        and opportunities > 0
        and transitions <= opportunities
    ):
        historical_reason = (
            f"Historically, distraction followed {transitions} of "
            f"{opportunities} observed {preceding_state} activity "
            "opportunities; this is an association, not a cause."
        )

    current_reason = (
        "Current FocusAI behavior signals show repeated application switching."
        if switching_supported else
        "Current FocusAI behavior signals indicate a possible focus interruption."
        if interruption_supported else None
    )
    if historical_reason and current_reason:
        return f"{historical_reason} {current_reason}"
    return "Elevated historical risk is supported by current FocusAI switching or interruption signals."


class InterventionController:
    """Keep recommendations, cooldowns, outcomes, and active metrics in memory."""

    def __init__(self):
        self._lock = threading.RLock()
        self._next_id = 1
        self._active_recommendation = None
        self._cooldown_until = {}
        self._outcomes = Counter()
        self._accepted_sessions = {}
        self._focus_tracker = None
        self._latest_result = None
        self._pending_break = None

    def _record_outcome(self, outcome, intervention_type=None):
        self._outcomes[outcome] += 1
        if self._active_recommendation and (
            self._active_recommendation.get("type") == intervention_type
        ):
            self._active_recommendation = None

    def _clear_expired_recommendation(self, monotonic_now):
        recommendation = self._active_recommendation
        if not recommendation:
            return
        if monotonic_now < recommendation["expires_monotonic"]:
            return

        intervention_type = recommendation["type"]
        self._record_outcome("ignored", intervention_type)
        self._cooldown_until[intervention_type] = (
            monotonic_now + IGNORED_COOLDOWN_SECONDS
        )

    @staticmethod
    def _candidate(current_behavior, predictive_focus, active_session, now):
        if active_session:
            return None

        behavior = _mapping(current_behavior)
        prediction = _mapping(predictive_focus)
        if behavior.get("status") != "active":
            return None

        if behavior.get("focus_state") == "focused" and _number(
            behavior.get("session_duration")
        ) >= SUSTAINED_AUTOMATIC_FOCUS_SECONDS:
            focused_minutes = _number(behavior.get("session_duration")) // 60
            return {
                "type": "break",
                "priority": "low",
                "message": "You've been focused for a sustained period. Consider taking a short break.",
                "reason": (
                    "The current automatic focus classification has lasted "
                    f"about {focused_minutes} minutes (the break suggestion "
                    "threshold is 60 minutes)."
                ),
                "evidence": {
                    "focus_state": "focused",
                    "session_duration_seconds": _number(
                        behavior.get("session_duration")
                    ),
                    "focus_score": _number(behavior.get("focus_score")),
                },
            }

        intelligence = _mapping(behavior.get("behavior_intelligence"))
        pattern = intelligence.get("pattern")
        reasoning = _mapping(behavior.get("ai_reasoning"))
        distraction = _mapping(behavior.get("distraction_intelligence"))
        voice = _mapping(behavior.get("voice_context"))
        voice_support = None
        if (
            voice.get("available")
            and voice.get("state") == "potential_distraction"
            and _number(voice.get("confidence")) >= 60
        ):
            voice_support = {
                "state": "potential_distraction",
                "confidence": _number(voice.get("confidence")),
                "timestamp": voice.get("timestamp"),
            }

        distraction_signal = _mapping(
            intelligence.get("meaningful_distraction")
        )
        if (
            behavior.get("focus_state") == "distracted"
            and reasoning.get("state") == "possible_distraction"
            and distraction.get("level") == "high"
            and distraction_signal.get("detected")
            and _number(distraction_signal.get("count")) >= 2
        ):
            return {
                "type": "reset",
                "priority": "high",
                "message": "Your recent activity includes repeated distraction. A short reset may help.",
                "reason": (
                    "Current FocusAI signals report a distracted state, high "
                    f"distraction intensity, and {int(_number(distraction_signal.get('count')))} "
                    "meaningful recent distraction episodes. These signals do "
                    "not establish why the distraction occurred."
                ),
                "evidence": {
                    "focus_state": "distracted",
                    "distraction_intensity": "high",
                    "recent_distraction_episodes": _number(
                        distraction_signal.get("count")
                    ),
                    "focus_score": _number(behavior.get("focus_score")),
                    **({"voice_context": voice_support} if voice_support else {}),
                },
            }

        repeated_switching = _mapping(intelligence.get("repeated_switching"))
        rapid_switching = _mapping(intelligence.get("rapid_switching"))
        focus_interruption = _mapping(intelligence.get("focus_interruption"))
        switching_supported = (
            pattern in {"repeated_switching", "rapid_switching"}
            and (
                repeated_switching.get("detected")
                or rapid_switching.get("detected")
            )
        )
        interruption_supported = (
            pattern == "focus_interruption"
            and focus_interruption.get("detected")
        )
        reasoning_supports_focus_loss = reasoning.get("state") in {
            "possible_focus_loss",
            "possible_distraction",
        }
        if (
            prediction.get("state") == "elevated"
            and reasoning_supports_focus_loss
            and (switching_supported or interruption_supported)
        ):
            return {
                "type": "deep_focus",
                "priority": "medium",
                "message": "Your current behavior matches a pattern where distractions have increased before. Want to start Deep Focus?",
                "reason": _deep_focus_reason(
                    prediction,
                    switching_supported,
                    interruption_supported,
                ),
                "evidence": {
                    "predictive_state": "elevated",
                    "predictive_confidence": prediction.get(
                        "confidence_level"
                    ),
                    "focus_state": behavior.get("focus_state"),
                    "behavior_pattern": pattern,
                    "recent_switches": _number(
                        intelligence.get("recent_switches")
                    ),
                    "focus_score": _number(behavior.get("focus_score")),
                    **({"voice_context": voice_support} if voice_support else {}),
                },
            }

        if behavior.get("focus_state") == "focused":
            return None

        return None

    @staticmethod
    def _response(recommendation, status="none", cooldown_seconds=0):
        if not recommendation:
            return {
                "available": status != "unavailable",
                "status": status,
                "should_intervene": False,
                "type": "none",
                "priority": "low",
                "message": None,
                "reason": None,
                "cooldown_seconds": max(0, int(cooldown_seconds)),
                "evidence": {},
            }

        return {
            "available": True,
            "status": "recommendation",
            "should_intervene": True,
            "intervention_id": recommendation["intervention_id"],
            "type": recommendation["type"],
            "priority": recommendation["priority"],
            "message": recommendation["message"],
            "reason": recommendation["reason"],
            "cooldown_seconds": recommendation["cooldown_seconds"],
            "evidence": deepcopy(recommendation["evidence"]),
        }

    def recommend(
        self,
        current_behavior,
        predictive_focus,
        active_session=None,
        now=None,
        predictive_unavailable=False,
    ):
        wall_now = now or datetime.now()
        monotonic_now = time.monotonic()
        with self._lock:
            if active_session:
                # A session appearing is not proof that this recommendation
                # was accepted; only the explicit ID/type action can do that.
                self._active_recommendation = None
                return self._response(None)

            candidate = None
            if self._pending_break and wall_now < self._pending_break["expires_at"]:
                candidate = deepcopy(self._pending_break["candidate"])
                candidate["support_kind"] = "completed_focus_session"
            elif self._pending_break:
                self._pending_break = None

            if candidate is None:
                candidate = self._candidate(
                    current_behavior,
                    predictive_focus,
                    active_session,
                    wall_now,
                )

            if self._active_recommendation:
                recommendation = self._active_recommendation
                pending_support_valid = (
                    recommendation.get("support_kind")
                    == "completed_focus_session"
                    and wall_now < recommendation.get("support_expires_at", wall_now)
                )
                evidence_still_valid = (
                    pending_support_valid
                    or (
                        candidate is not None
                        and candidate.get("type") == recommendation.get("type")
                    )
                )
                if not evidence_still_valid:
                    self._active_recommendation = None
                elif monotonic_now < recommendation["expires_monotonic"]:
                    return self._response(recommendation)
                else:
                    self._clear_expired_recommendation(monotonic_now)

            if candidate is None:
                behavior = _mapping(current_behavior)
                if predictive_unavailable:
                    return self._response(
                        None,
                        status="unavailable",
                    )
                prediction = _mapping(predictive_focus)
                if (
                    behavior.get("status") != "active"
                    or prediction.get("state") == "insufficient_data"
                    or prediction.get("available") is False
                ):
                    return self._response(
                        None,
                        status="insufficient_evidence",
                    )
                return self._response(None)

            intervention_type = candidate["type"]
            cooldown_until = self._cooldown_until.get(intervention_type, 0)
            remaining = cooldown_until - monotonic_now
            if remaining > 0:
                return self._response(None, cooldown_seconds=remaining)

            intervention_id = self._next_id
            self._next_id += 1
            candidate.update({
                "intervention_id": intervention_id,
                "shown_at": wall_now.isoformat(timespec="seconds"),
                "expires_monotonic": (
                    monotonic_now + RECOMMENDATION_TTL_SECONDS
                ),
                "cooldown_seconds": RECOMMENDATION_TTL_SECONDS,
            })
            if candidate.get("support_kind") == "completed_focus_session":
                candidate["support_expires_at"] = (
                    self._pending_break["expires_at"]
                    if self._pending_break
                    else wall_now + timedelta(minutes=30)
                )
            self._active_recommendation = candidate
            self._cooldown_until[intervention_type] = (
                monotonic_now + RECOMMENDATION_TTL_SECONDS
            )
            self._outcomes["shown"] += 1
            self._pending_break = None
            return self._response(candidate)

    def dismiss(self, intervention_id=None):
        with self._lock:
            recommendation = self._active_recommendation
            if not recommendation:
                return {"accepted": False, "message": "There is no active recommendation to dismiss."}
            if (
                intervention_id is not None
                and str(intervention_id)
                != str(recommendation["intervention_id"])
            ):
                return {"accepted": False, "message": "That recommendation is no longer active."}

            intervention_type = recommendation["type"]
            self._record_outcome("dismissed", intervention_type)
            self._cooldown_until[intervention_type] = (
                time.monotonic() + DISMISSED_COOLDOWN_SECONDS
            )
            return {
                "accepted": True,
                "cooldown_seconds": DISMISSED_COOLDOWN_SECONDS,
            }

    def accept(self, intervention_id, requested_type, session):
        if not session or not intervention_id or not requested_type:
            return False
        with self._lock:
            recommendation = self._active_recommendation
            if not recommendation:
                return False
            if time.monotonic() >= recommendation["expires_monotonic"]:
                self._clear_expired_recommendation(time.monotonic())
                return False
            if str(intervention_id) != str(
                recommendation["intervention_id"]
            ):
                return False

            intervention_type = recommendation["type"]
            if intervention_type != requested_type:
                return False
            expected_session_type = (
                "focus" if intervention_type == "deep_focus" else "break"
            )
            if (
                session.get("session_type") != expected_session_type
            ):
                return False
            session_id = session.get("id")
            self._record_outcome("accepted", intervention_type)
            self._cooldown_until[intervention_type] = (
                time.monotonic() + ACCEPTED_COOLDOWN_SECONDS
            )
            if (
                session_id is not None
                and session.get("session_type") == "focus"
            ):
                self._accepted_sessions[str(session_id)] = intervention_type
            return True

    def can_accept(self, intervention_id, requested_type, session_type):
        if not intervention_id or not requested_type:
            return False
        expected_session_type = (
            "focus" if requested_type == "deep_focus" else "break"
            if requested_type in {"break", "reset"}
            else None
        )
        if expected_session_type != session_type:
            return False
        with self._lock:
            recommendation = self._active_recommendation
            monotonic_now = time.monotonic()
            if (
                recommendation
                and monotonic_now >= recommendation["expires_monotonic"]
            ):
                self._clear_expired_recommendation(monotonic_now)
                recommendation = None
            return bool(
                recommendation
                and str(intervention_id)
                == str(recommendation.get("intervention_id"))
                and requested_type == recommendation.get("type")
            )

    def _start_tracker(
        self,
        session,
        focus_state,
        focus_score,
        total_switches,
        now,
        observation_is_fresh=True,
    ):
        started_at = _timestamp(session.get("started_at")) or now
        if started_at > now:
            started_at = now
        planned = _number(
            session.get(
                "planned_duration_seconds",
                session.get("duration_seconds"),
            )
        )
        self._focus_tracker = {
            "session_id": session.get("id"),
            "started_at": started_at,
            "ends_at": _timestamp(session.get("ends_at")),
            "planned_duration_seconds": planned,
            "tracking_started_at": now,
            "last_observed_at": now,
            "last_sample_valid": bool(observation_is_fresh),
            "last_focus_state": focus_state,
            "last_focus_score": _number(focus_score),
            "last_switch_total": _number(total_switches),
            "observed_seconds": 0,
            "focused_seconds": 0,
            "distracted_seconds": 0,
            "neutral_seconds": 0,
            "distraction_count": int(
                observation_is_fresh and focus_state == "distracted"
            ),
            "interruptions": 0,
            "switch_count": 0,
            "switch_count_complete": True,
        }

    def _record_sample(self, focus_state, focus_score, total_switches, now):
        tracker = self._focus_tracker
        previous_time = tracker["last_observed_at"]
        if now < previous_time:
            now = previous_time
        gap = max(0.0, (now - previous_time).total_seconds())
        prior_sample_valid = tracker["last_sample_valid"]
        continuous_observation = (
            prior_sample_valid
            and 0 < gap <= MAX_SAMPLE_GAP_SECONDS
        )
        if continuous_observation:
            # Flooring avoids accumulating more observed time than elapsed.
            elapsed = int(gap)
            tracker["observed_seconds"] += elapsed
            prior_state = tracker["last_focus_state"]
            if prior_state == "focused":
                tracker["focused_seconds"] += elapsed
            elif prior_state == "distracted":
                tracker["distracted_seconds"] += elapsed
            else:
                tracker["neutral_seconds"] += elapsed

        prior_state = tracker["last_focus_state"]
        if (
            continuous_observation
            and focus_state == "distracted"
            and prior_state != "distracted"
        ):
            tracker["distraction_count"] += 1
            if prior_state == "focused":
                tracker["interruptions"] += 1

        switch_total = _number(total_switches)
        prior_switch_total = tracker["last_switch_total"]
        if switch_total >= prior_switch_total:
            tracker["switch_count"] += switch_total - prior_switch_total
        else:
            tracker["switch_count_complete"] = False
        tracker["last_switch_total"] = switch_total
        tracker["last_focus_state"] = focus_state
        tracker["last_focus_score"] = _number(focus_score)
        tracker["last_observed_at"] = now
        tracker["last_sample_valid"] = True

    def _snapshot(self, tracker, now, final_session=None):
        session = final_session or {}
        actual_seconds = (
            _number(session.get("actual_duration_seconds"))
            if final_session
            else min(
                tracker["planned_duration_seconds"],
                max(0, int((now - tracker["started_at"]).total_seconds())),
            )
        )
        actual_seconds = max(0, actual_seconds)
        classified_seconds = (
            tracker["focused_seconds"] + tracker["distracted_seconds"]
        )
        focus_quality = {
            "available": classified_seconds > 0,
            "tracked_focus_share": (
                round(
                    tracker["focused_seconds"] / classified_seconds,
                    3,
                )
                if classified_seconds > 0 else None
            ),
            "focused_seconds": tracker["focused_seconds"],
            "distracted_seconds": tracker["distracted_seconds"],
            "classified_seconds": classified_seconds,
            "label": "Tracked focused share; this is not a measure of productivity.",
        }
        coverage = (
            round(min(1, tracker["observed_seconds"] / actual_seconds), 3)
            if actual_seconds > 0 else 0
        )
        started_close_to_session = (
            tracker["tracking_started_at"]
            <= tracker["started_at"] + timedelta(seconds=2)
        )
        return {
            "session_id": tracker["session_id"],
            "planned_duration_seconds": tracker[
                "planned_duration_seconds"
            ],
            "actual_duration_seconds": actual_seconds,
            "focus_state": tracker["last_focus_state"],
            "focus_score": tracker["last_focus_score"],
            "measurements_available": tracker["observed_seconds"] > 0,
            "focused_seconds": tracker["focused_seconds"],
            "distracted_seconds": tracker["distracted_seconds"],
            "distraction_count": tracker["distraction_count"],
            "interruptions": tracker["interruptions"],
            "switch_count": tracker["switch_count"],
            "switch_count_complete": bool(
                tracker["switch_count_complete"]
                and started_close_to_session
            ),
            "observed_seconds": tracker["observed_seconds"],
            "observation_coverage": coverage,
            "metrics_complete": bool(
                started_close_to_session and coverage >= 0.8
            ),
            "metrics_note": (
                "Metrics are sampled from the existing live monitor. Coverage may be partial after a backend restart or monitoring gap."
            ),
            "focus_quality": focus_quality,
        }

    def _finalize(
        self,
        session,
        now,
        status_override=None,
        record_final_observation=True,
    ):
        tracker = self._focus_tracker
        if not tracker:
            return None

        if session and record_final_observation:
            self._record_sample(
                tracker["last_focus_state"],
                tracker["last_focus_score"],
                tracker["last_switch_total"],
                now,
            )
        finished = session or {}
        status = status_override or finished.get("status")
        result = self._snapshot(tracker, now, finished or None)
        result.update({
            "result_id": f"focus-session-{tracker['session_id']}",
            "completed": status == "completed",
            "status": status or "ended_early",
        })
        if result["completed"]:
            result["summary"] = (
                f"Deep Focus completed after {result['actual_duration_seconds']} seconds. "
                f"FocusAI observed {result['distraction_count']} distraction episode(s) "
                f"and {result['switch_count']} confirmed app switch(es)."
            )
        else:
            result["summary"] = (
                f"Deep Focus ended after {result['actual_duration_seconds']} seconds. "
                f"FocusAI observed {result['distraction_count']} distraction episode(s) "
                f"and {result['switch_count']} confirmed app switch(es)."
            )

        self._latest_result = result
        accepted_type = self._accepted_sessions.pop(
            str(tracker["session_id"]), None
        )
        if accepted_type and result["completed"]:
            self._outcomes["completed"] += 1

        if (
            result["completed"]
            and result["actual_duration_seconds"]
            >= SUSTAINED_MANUAL_FOCUS_SECONDS
        ):
            self._pending_break = {
                "expires_at": now + timedelta(minutes=30),
                "candidate": {
                    "type": "break",
                    "priority": "low",
                    "message": "You've completed a sustained focus period. Consider taking a short break.",
                    "reason": "Your completed user-controlled focus session lasted at least 25 minutes.",
                    "evidence": {
                        "completed_focus_seconds": result[
                            "actual_duration_seconds"
                        ],
                        "focus_score": tracker["last_focus_score"],
                    },
                },
            }

        self._focus_tracker = None
        return result

    def observe(
        self,
        active_session,
        focus_state="neutral",
        focus_score=0,
        total_switches=0,
        now=None,
    ):
        now = now or datetime.now()
        with self._lock:
            active_focus = (
                active_session
                and active_session.get("session_type") == "focus"
                and active_session.get("status") == "active"
            )
            if active_focus:
                session_id = active_session.get("id")
                if (
                    self._focus_tracker
                    and str(self._focus_tracker["session_id"])
                    != str(session_id)
                ):
                    prior = self._focus_tracker
                    prior_ends = _timestamp(
                        prior.get("ends_at")
                    )
                    self._finalize(
                        None,
                        now,
                        "completed" if prior_ends and now >= prior_ends else "ended_early",
                    )

                if not self._focus_tracker:
                    self._start_tracker(
                        active_session,
                        focus_state,
                        focus_score,
                        total_switches,
                        now,
                        observation_is_fresh=True,
                    )
                else:
                    self._record_sample(
                        focus_state,
                        focus_score,
                        total_switches,
                        now,
                    )
                return self._snapshot(self._focus_tracker, now)

            if self._focus_tracker:
                end_time = _timestamp(
                    self._focus_tracker.get("ends_at")
                )
                status = (
                    "completed" if end_time and now >= end_time
                    else "ended_early"
                )
                return self._finalize(None, now, status)
            return None

    def start(
        self,
        session,
        focus_state,
        focus_score,
        total_switches,
        now=None,
        observation_is_fresh=True,
    ):
        if not session or session.get("session_type") != "focus":
            return None
        now = now or datetime.now()
        with self._lock:
            self._start_tracker(
                session,
                focus_state,
                focus_score,
                total_switches,
                now,
                observation_is_fresh=observation_is_fresh,
            )
            return self._snapshot(self._focus_tracker, now)

    def finish(
        self,
        session,
        focus_state,
        focus_score,
        total_switches,
        now=None,
        observation_is_fresh=True,
    ):
        now = now or datetime.now()
        with self._lock:
            if not session or session.get("session_type") != "focus":
                return None
            session_id = session.get("id")
            if (
                not self._focus_tracker
                or str(self._focus_tracker["session_id"]) != str(session_id)
            ):
                self._start_tracker(
                    {
                        **session,
                        "status": "active",
                    },
                    focus_state,
                    focus_score,
                    total_switches,
                    now,
                    observation_is_fresh=False,
                )
            return self._finalize(
                session,
                now,
                record_final_observation=observation_is_fresh,
            )

    def active_metrics(self, active_session, now=None):
        if not active_session or active_session.get("session_type") != "focus":
            return None
        now = now or datetime.now()
        with self._lock:
            if (
                not self._focus_tracker
                or str(self._focus_tracker["session_id"])
                != str(active_session.get("id"))
            ):
                return None
            return self._snapshot(self._focus_tracker, now)

    def pop_latest_result(self):
        with self._lock:
            result = self._latest_result
            self._latest_result = None
            return deepcopy(result)

    def latest_result(self):
        """Read the latest result without making a GET request consume it."""
        with self._lock:
            return deepcopy(self._latest_result)

    def acknowledge_result(self, result_id):
        with self._lock:
            if (
                self._latest_result
                and result_id == self._latest_result.get("result_id")
            ):
                self._latest_result = None
                return True
            return False

    def outcome_counts(self):
        with self._lock:
            return dict(self._outcomes)

    def clear_activity_recommendation(self):
        """Drop an activity-derived live recommendation after history deletion."""
        with self._lock:
            self._active_recommendation = None
            self._cooldown_until.clear()


controller = InterventionController()


def reset_activity_recommendation_state():
    controller.clear_activity_recommendation()


def get_intervention(
    current_behavior,
    predictive_focus,
    active_session=None,
    predictive_unavailable=False,
    now=None,
):
    return controller.recommend(
        current_behavior,
        predictive_focus,
        active_session,
        now,
        predictive_unavailable,
    )


def dismiss_intervention(intervention_id=None):
    return controller.dismiss(intervention_id)


def accept_intervention(intervention_id, intervention_type, session):
    return controller.accept(intervention_id, intervention_type, session)


def can_accept_intervention(intervention_id, intervention_type, session_type):
    return controller.can_accept(
        intervention_id,
        intervention_type,
        session_type,
    )


def observe_focus_session(
    active_session,
    focus_state,
    focus_score,
    total_switches,
    now=None,
):
    return controller.observe(
        active_session,
        focus_state,
        focus_score,
        total_switches,
        now,
    )


def start_focus_tracking(
    session,
    focus_state,
    focus_score,
    total_switches,
    now=None,
    observation_is_fresh=True,
):
    return controller.start(
        session,
        focus_state,
        focus_score,
        total_switches,
        now,
        observation_is_fresh,
    )


def finish_focus_tracking(
    session,
    focus_state,
    focus_score,
    total_switches,
    now=None,
    observation_is_fresh=True,
):
    return controller.finish(
        session,
        focus_state,
        focus_score,
        total_switches,
        now,
        observation_is_fresh,
    )


def get_active_focus_metrics(active_session, now=None):
    return controller.active_metrics(
        active_session,
        now,
    )


def pop_deep_focus_result():
    return controller.pop_latest_result()


def get_deep_focus_result():
    return controller.latest_result()


def acknowledge_deep_focus_result(result_id):
    return controller.acknowledge_result(result_id)
