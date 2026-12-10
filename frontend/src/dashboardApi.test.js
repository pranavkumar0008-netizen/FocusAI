import assert from "node:assert/strict";
import test from "node:test";

import { fetchDashboardJson } from "./dashboardApi.js";

test("dashboard API returns JSON from a successful response", async () => {
  const data = await fetchDashboardJson("/api/status", async (url) => {
    assert.equal(url, "/api/status");
    return { ok: true, json: async () => ({ status: "online" }) };
  });
  assert.deepEqual(data, { status: "online" });
});

test("dashboard API identifies an HTTP failure without exposing response content", async () => {
  await assert.rejects(
    fetchDashboardJson("/api/activity", async () => ({
      ok: false,
      status: 503,
      text: async () => "private internal error",
    })),
    /\/api\/activity \(HTTP 503\)/,
  );
});

test("dashboard API identifies network or CORS failures by endpoint", async () => {
  await assert.rejects(
    fetchDashboardJson("/api/baseline", async () => {
      throw new Error("private browser detail");
    }),
    /\/api\/baseline \(network or CORS\)/,
  );
});
