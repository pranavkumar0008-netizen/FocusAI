export const LIVE_BEHAVIOR_FRESHNESS_MS = 5000;

export function getDailyStatsDisplay(stats, backendOnline = true) {
  if (!backendOnline) {
    return { status: "unavailable", available: false, message: "Daily statistics are temporarily unavailable." };
  }
  if (stats?.available == null) {
    return { status: "loading", available: false, message: "Loading daily observations..." };
  }
  if (stats.available !== true) {
    return { status: "no_observations", available: false, message: "No activity observations yet." };
  }

  const classifiedSeconds = Number(stats.classified_activity_seconds);
  const hasFocusShare = stats.focus_share_available === true &&
    Number.isFinite(classifiedSeconds) && classifiedSeconds > 0;
  return {
    status: "available",
    available: true,
    focusSeconds: Number(stats.focus_seconds) || 0,
    distractionSeconds: Number(stats.distraction_seconds) || 0,
    distractionRecords: Number(stats.distraction_count) || 0,
    focusSharePercent: hasFocusShare
      ? Math.round((Number(stats.focus_seconds) / classifiedSeconds) * 100)
      : null,
    message: hasFocusShare ? null : "Not enough classified activity for a focus share.",
  };
}

export function getBaselineComparisonDisplay(
  comparison,
  liveBehaviorFresh = comparison?.current_data_available === true,
) {
  const baselineAvailable = comparison?.baseline_available === true;
  const currentAvailable = comparison?.current_data_available === true &&
    liveBehaviorFresh;
  if (!currentAvailable) {
    return {
      headline: baselineAvailable ? "Current status unavailable" : "Learning",
      detail: comparison?.current_data_status === "paused"
        ? "Monitoring paused"
        : "No fresh current comparison",
    };
  }
  return {
    headline: comparison?.switch_comparison === "high"
      ? "Above usual"
      : baselineAvailable ? "Within range" : "Learning",
    detail: "Personal pattern",
  };
}

export function getSessionRemainingSeconds(session, now = Date.now()) {
  const endsAt = Date.parse(session?.ends_at);
  if (!Number.isFinite(endsAt)) return 0;
  return Math.max(0, Math.ceil((endsAt - now) / 1000));
}

export function getSessionElapsedSeconds(session, now = Date.now()) {
  const startedAt = Date.parse(session?.started_at);
  const plannedSeconds = Number(
    session?.planned_duration_seconds ?? session?.duration_seconds
  );
  if (!Number.isFinite(startedAt) || !Number.isFinite(plannedSeconds)) return 0;
  return Math.max(0, Math.min(plannedSeconds, Math.floor((now - startedAt) / 1000)));
}

export function isExpiredSessionEndResponse(path, status) {
  return path === "/api/user-session/end" && status === 404;
}

export function getSessionActionFailureMessage({
  path,
  status,
  responseMessage,
  refreshedSession,
}) {
  if (isExpiredSessionEndResponse(path, status)) {
    if (refreshedSession === null) return null;
    if (refreshedSession === undefined) {
      return "The session may have ended, but FocusAI could not refresh its state. Check your connection and try again.";
    }
    return "The session is still active, but FocusAI could not end it. Please try again.";
  }
  return responseMessage || "Unable to update the timer.";
}

export function getDeepFocusObservationStatus(metrics) {
  const coverage = Number(metrics?.observation_coverage);
  if (!metrics || !Number.isFinite(coverage) || coverage <= 0) {
    return {
      status: "unavailable",
      coverage: 0,
      message: "No monitoring observations recorded; event counts are unavailable.",
    };
  }

  const normalizedCoverage = Math.min(1, coverage);
  const partial = normalizedCoverage < 1 || metrics.metrics_complete === false;
  const percent = Math.round(normalizedCoverage * 100);
  return {
    status: partial ? "partial" : "complete",
    coverage: normalizedCoverage,
    message: partial
      ? `Partial monitoring coverage (${percent}% of elapsed time); counts describe the observed period only.`
      : "Monitoring observations cover the full session.",
  };
}

export function formatDeepFocusMetric(metrics, key) {
  const observation = getDeepFocusObservationStatus(metrics);
  if (observation.status === "unavailable") return "Not enough monitoring data";
  const value = Number(metrics?.[key]);
  if (!Number.isFinite(value)) return "Unavailable";
  const partial = observation.status === "partial" || (
    key === "switch_count" && metrics.switch_count_complete === false
  );
  return partial ? `${value} (observed period)` : String(value);
}

export function getDeepFocusSummaryMessage(result) {
  if (!result) return "";
  if (getDeepFocusObservationStatus(result).status === "unavailable") {
    return result.completed
      ? "Deep Focus completed, but there was not enough monitoring data to summarize distractions or switches."
      : "Deep Focus ended early, but there was not enough monitoring data to summarize distractions or switches.";
  }
  return result.summary || "Deep Focus session ended.";
}

export function getPersistedDeepFocusMetrics(session) {
  if (
    session?.deep_focus_metrics_available !== 1 &&
    session?.deep_focus_metrics_available !== true
  ) {
    return null;
  }
  return {
    observation_coverage: session.deep_focus_observation_coverage,
    metrics_complete: session.deep_focus_metrics_complete === 1 ||
      session.deep_focus_metrics_complete === true,
    focused_seconds: session.deep_focus_focused_seconds,
    distracted_seconds: session.deep_focus_distracted_seconds,
    distraction_count: session.deep_focus_distraction_count,
    interruptions: session.deep_focus_interruptions,
    switch_count: session.deep_focus_switch_count,
    switch_count_complete: session.deep_focus_switch_count_complete === 1 ||
      session.deep_focus_switch_count_complete === true,
  };
}

export function getPersistedMeasurementUnavailableMessage(session) {
  if (session?.deep_focus_metrics_available === 0 ||
      session?.deep_focus_metrics_available === false) {
    return "No monitoring measurements were available for this session.";
  }
  return "Measurements are unavailable for this session.";
}

const unavailableAssessment = (status, label, message) => ({
  status,
  label,
  message,
  isFresh: false,
  reasoning: null,
});

export function getLiveFocusAssessment({
  activity,
  backendOnline,
  monitoringEnabled,
  loading = false,
  now = Date.now(),
}) {
  if (loading) {
    return unavailableAssessment("loading", "Checking status", "Waiting for monitoring status.");
  }

  if (!backendOnline) {
    return unavailableAssessment("unavailable", "FocusAI unavailable", "The local FocusAI backend is not responding.");
  }

  if (monitoringEnabled === false || activity?.status === "paused") {
    return unavailableAssessment("paused", "Monitoring paused", "No live activity is being collected. Existing history is unchanged.");
  }

  if (activity?.status === "starting") {
    return unavailableAssessment("loading", "Waiting for activity", "FocusAI is waiting for its first activity snapshot.");
  }

  if (activity?.status === "idle") {
    return unavailableAssessment("away", "Away", "No keyboard or mouse use for a while, so this time is not being counted.");
  }

  if (activity?.status !== "active") {
    return unavailableAssessment("unavailable", "Activity unavailable", "FocusAI does not have a current activity snapshot.");
  }

  const updatedAt = Number(activity.updated_at);
  const ageMs = now - updatedAt * 1000;
  if (!Number.isFinite(updatedAt) || ageMs < 0 || ageMs > LIVE_BEHAVIOR_FRESHNESS_MS) {
    return unavailableAssessment("stale", "Activity is stale", "The last activity snapshot is no longer fresh enough for a current assessment.");
  }

  const reasoning = activity.ai_reasoning;
  const reasoningState = reasoning?.state;
  const statusByReasoning = {
    focused: ["focused", "Focused"],
    possible_distraction: ["potentially_distracted", "Potentially distracted"],
    possible_focus_loss: ["potentially_distracted", "Potential focus loss"],
    uncertain: ["uncertain", "Uncertain"],
  };
  const assessment = statusByReasoning[reasoningState];

  if (!assessment) {
    return {
      status: "uncertain",
      label: "Uncertain",
      message: "Live activity is available, but FocusAI does not have a usable reasoning result yet.",
      isFresh: true,
      reasoning: null,
    };
  }

  return {
    status: assessment[0],
    label: assessment[1],
    message: reasoning.summary || "FocusAI has not provided a current explanation.",
    isFresh: true,
    reasoning,
  };
}
