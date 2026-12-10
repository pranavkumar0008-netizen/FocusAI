import assert from "node:assert/strict";
import test from "node:test";

import {
  formatDeepFocusMetric,
  getDeepFocusObservationStatus,
  getDeepFocusSummaryMessage,
  getDailyStatsDisplay,
  getBaselineComparisonDisplay,
  getLiveFocusAssessment,
  getPersistedDeepFocusMetrics,
  getPersistedMeasurementUnavailableMessage,
  getSessionActionFailureMessage,
  getSessionElapsedSeconds,
  getSessionRemainingSeconds,
  isExpiredSessionEndResponse,
  LIVE_BEHAVIOR_FRESHNESS_MS,
} from "./focusStatus.js";

const now = 1_800_000_000_000;
const makeActivity = (state = "focused", updatedAt = now / 1000) => ({
  status: "active",
  updated_at: updatedAt,
  ai_reasoning: {
    state,
    summary: "Current evidence summary.",
    reasons: ["Observed supporting signal."],
    confidence_level: "medium",
  },
});

const assess = (activity, extra = {}) => getLiveFocusAssessment({
  activity,
  backendOnline: true,
  monitoringEnabled: true,
  now,
  ...extra,
});

test("maps focused, potential distraction, and uncertain reasoning states", () => {
  assert.equal(assess(makeActivity("focused")).label, "Focused");
  assert.equal(assess(makeActivity("possible_distraction")).label, "Potentially distracted");
  assert.equal(assess(makeActivity("possible_focus_loss")).label, "Potential focus loss");
  assert.equal(assess(makeActivity("uncertain")).status, "uncertain");
});

test("paused monitoring is not presented as a focus conclusion", () => {
  const result = assess(makeActivity(), { monitoringEnabled: false });
  assert.equal(result.status, "paused");
  assert.equal(result.isFresh, false);
});

test("stale or missing activity is unavailable, not focused", () => {
  const stale = makeActivity("focused", (now - LIVE_BEHAVIOR_FRESHNESS_MS - 1) / 1000);
  assert.equal(assess(stale).status, "stale");
  assert.equal(assess({ status: "active", ai_reasoning: { state: "focused" } }).isFresh, false);
});

test("backend failure and missing reasoning are represented without fabricated conclusions", () => {
  assert.equal(assess(makeActivity(), { backendOnline: false }).status, "unavailable");
  const missingReasoning = assess({ ...makeActivity(), ai_reasoning: null });
  assert.equal(missingReasoning.status, "uncertain");
  assert.match(missingReasoning.message, /usable reasoning result/);
});

test("freshness boundary follows the backend's five-second behavior window", () => {
  const atBoundary = makeActivity("focused", (now - LIVE_BEHAVIOR_FRESHNESS_MS) / 1000);
  assert.equal(assess(atBoundary).status, "focused");
});

test("session countdown derives from persisted timestamps and restores consistently", () => {
  const session = {
    started_at: new Date(now - 12_000).toISOString(),
    ends_at: new Date(now + 1_488_000).toISOString(),
    planned_duration_seconds: 1500,
  };
  assert.equal(getSessionRemainingSeconds(session, now), 1488);
  assert.equal(getSessionElapsedSeconds(session, now), 12);
  // A remount/reload uses the same server timestamps, not accumulated ticks.
  assert.equal(getSessionRemainingSeconds({ ...session }, now), 1488);
  assert.equal(getSessionRemainingSeconds(session, now + 1_500_000), 0);
  assert.equal(getSessionElapsedSeconds(session, now + 1_500_000), 1500);
});

test("invalid and overrun timestamps never produce negative or over-planned timer values", () => {
  assert.equal(getSessionRemainingSeconds({ ends_at: "invalid" }, now), 0);
  assert.equal(getSessionElapsedSeconds({ started_at: "invalid", duration_seconds: 60 }, now), 0);
  assert.equal(getSessionElapsedSeconds({
    started_at: new Date(now - 120_000).toISOString(),
    duration_seconds: 60,
  }, now), 60);
});

test("expired end-session response refresh can reconcile instead of showing a false error", () => {
  assert.equal(isExpiredSessionEndResponse("/api/user-session/end", 404), true);
  assert.equal(isExpiredSessionEndResponse("/api/user-session/end", 500), false);
  assert.equal(isExpiredSessionEndResponse("/api/user-session/start", 404), false);
  assert.equal(getSessionActionFailureMessage({
    path: "/api/user-session/end",
    status: 404,
    refreshedSession: null,
  }), null);
  assert.match(getSessionActionFailureMessage({
    path: "/api/user-session/end",
    status: 404,
    refreshedSession: { id: 7 },
  }), /still active/);
});

test("genuine API errors remain visible and failed expiry refresh is explained", () => {
  assert.equal(getSessionActionFailureMessage({
    path: "/api/user-session/end",
    status: 500,
    responseMessage: "Database unavailable",
  }), "Database unavailable");
  assert.match(getSessionActionFailureMessage({
    path: "/api/user-session/end",
    status: 404,
    refreshedSession: undefined,
  }), /could not refresh/);
});

test("zero or unavailable monitoring coverage never presents event counts as zero", () => {
  assert.equal(getDeepFocusObservationStatus({ observation_coverage: 0 }).status, "unavailable");
  assert.equal(formatDeepFocusMetric({ observation_coverage: 0, distraction_count: 0 }, "distraction_count"), "Not enough monitoring data");
  assert.match(getDeepFocusSummaryMessage({ completed: true, summary: "0 distractions", observation_coverage: 0 }), /not enough monitoring data/i);
  assert.match(getDeepFocusObservationStatus(null).message, /No monitoring observations/);
});

test("measured zero events remain visible and partial measurements are labeled", () => {
  const measured = { observation_coverage: 1, distraction_count: 0, switch_count: 0 };
  assert.equal(formatDeepFocusMetric(measured, "distraction_count"), "0");
  assert.equal(formatDeepFocusMetric(measured, "switch_count"), "0");

  const partial = { observation_coverage: 0.4, distraction_count: 0, switch_count: 0 };
  assert.equal(formatDeepFocusMetric(partial, "distraction_count"), "0 (observed period)");
  assert.match(getDeepFocusObservationStatus(partial).message, /observed period only/);
});

test("missing metrics stay unavailable even when there was some observation coverage", () => {
  assert.equal(formatDeepFocusMetric({ observation_coverage: 0.5 }, "switch_count"), "Unavailable");
});

test("persisted session measurements preserve unavailable, measured zero, and partial states", () => {
  const legacySession = { deep_focus_metrics_available: null };
  assert.equal(getPersistedDeepFocusMetrics(legacySession), null);
  assert.match(getPersistedMeasurementUnavailableMessage(legacySession), /unavailable/);

  const unobservedSession = { deep_focus_metrics_available: 0 };
  assert.equal(getPersistedDeepFocusMetrics(unobservedSession), null);
  assert.match(getPersistedMeasurementUnavailableMessage(unobservedSession), /No monitoring measurements/);

  const measuredZero = getPersistedDeepFocusMetrics({
    deep_focus_metrics_available: 1,
    deep_focus_observed_seconds: 60,
    deep_focus_observation_coverage: 1,
    deep_focus_metrics_complete: 1,
    deep_focus_focused_seconds: 60,
    deep_focus_distracted_seconds: 0,
    deep_focus_distraction_count: 0,
    deep_focus_interruptions: 0,
    deep_focus_switch_count: 0,
    deep_focus_switch_count_complete: 1,
  });
  assert.equal(formatDeepFocusMetric(measuredZero, "distraction_count"), "0");
  assert.equal(formatDeepFocusMetric(measuredZero, "switch_count"), "0");

  const partial = getPersistedDeepFocusMetrics({
    deep_focus_metrics_available: 1,
    deep_focus_observed_seconds: 20,
    deep_focus_observation_coverage: 0.25,
    deep_focus_metrics_complete: 0,
    deep_focus_focused_seconds: 20,
    deep_focus_distracted_seconds: 0,
    deep_focus_distraction_count: 0,
    deep_focus_interruptions: 0,
    deep_focus_switch_count: 1,
    deep_focus_switch_count_complete: 0,
  });
  assert.equal(formatDeepFocusMetric(partial, "distraction_count"), "0 (observed period)");
  assert.equal(formatDeepFocusMetric(partial, "switch_count"), "1 (observed period)");
  assert.match(getDeepFocusObservationStatus(partial).message, /observed period only/);
});

test("daily statistics distinguish no observations, unavailable data, and measured zero", () => {
  assert.equal(getDailyStatsDisplay({ available: null }).status, "loading");
  assert.equal(getDailyStatsDisplay({ available: false }).status, "no_observations");
  assert.equal(getDailyStatsDisplay({ available: true }, false).status, "unavailable");

  const measured = getDailyStatsDisplay({
    available: true,
    focus_seconds: 0,
    distraction_seconds: 0,
    distraction_count: 0,
    classified_activity_seconds: 0,
    focus_share_available: false,
  });
  assert.equal(measured.available, true);
  assert.equal(measured.focusSeconds, 0);
  assert.equal(measured.distractionRecords, 0);
  assert.equal(measured.focusSharePercent, null);

  const classified = getDailyStatsDisplay({
    available: true,
    focus_seconds: 120,
    distraction_seconds: 60,
    distraction_count: 0,
    classified_activity_seconds: 180,
    focus_share_available: true,
  });
  assert.equal(classified.focusSharePercent, 67);
  assert.equal(classified.distractionRecords, 0);
});

test("baseline UI keeps historical availability separate from current comparison freshness", () => {
  assert.deepEqual(getBaselineComparisonDisplay({
    baseline_available: true,
    current_data_available: false,
    current_data_status: "paused",
    switch_comparison: "normal",
  }), {
    headline: "Current status unavailable",
    detail: "Monitoring paused",
  });
  assert.deepEqual(getBaselineComparisonDisplay({
    baseline_available: true,
    current_data_available: true,
    switch_comparison: "high",
  }), {
    headline: "Above usual",
    detail: "Personal pattern",
  });
  assert.equal(getBaselineComparisonDisplay({
    baseline_available: true,
    current_data_available: true,
    switch_comparison: "normal",
  }, false).headline, "Current status unavailable");
});
