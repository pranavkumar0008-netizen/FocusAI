import test from "node:test";
import assert from "node:assert/strict";

import { getExportFilename, parseDataExport } from "./dataExport.js";

const makeExport = (overrides = {}) => ({
  format: "focusai-privacy-export",
  format_version: 1,
  exported_at: "2026-10-24T12:00:00+05:30",
  empty: true,
  data: { activity_records: [], user_sessions: [] },
  ...overrides,
});

test("validates an empty export as empty stored history", () => {
  const result = parseDataExport(JSON.stringify(makeExport()));
  assert.equal(result.empty, true);
  assert.deepEqual(result.data, { activity_records: [], user_sessions: [] });
});

test("validates populated exports without changing measured zero or null values", () => {
  const result = parseDataExport(JSON.stringify(makeExport({
    empty: false,
    data: {
      activity_records: [{ id: 1, process: "Code.exe", duration_seconds: 60 }],
      user_sessions: [{
        id: 3,
        deep_focus_metrics_available: 1,
        deep_focus_distraction_count: 0,
        deep_focus_switch_count: null,
        deep_focus_observation_coverage: 0.5,
      }],
    },
  })));
  assert.equal(result.data.user_sessions[0].deep_focus_distraction_count, 0);
  assert.equal(result.data.user_sessions[0].deep_focus_switch_count, null);
  assert.equal(result.data.user_sessions[0].deep_focus_observation_coverage, 0.5);
});

test("rejects malformed or incomplete export responses", () => {
  assert.throws(() => parseDataExport("not json"), /valid JSON/);
  assert.throws(() => parseDataExport(JSON.stringify({ ...makeExport(), format_version: 2 })), /incomplete/);
  assert.throws(() => parseDataExport(JSON.stringify(makeExport({ empty: false }))), /incomplete/);
});

test("uses only safe server filenames and falls back otherwise", () => {
  assert.equal(
    getExportFilename('attachment; filename="focusai-data-export-20261024.json"'),
    "focusai-data-export-20261024.json",
  );
  assert.equal(getExportFilename('attachment; filename="../../secrets.json"'), "focusai-data-export.json");
  assert.equal(getExportFilename(null), "focusai-data-export.json");
});
