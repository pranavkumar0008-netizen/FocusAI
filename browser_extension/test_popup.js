const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const popupScript = fs.readFileSync(`${__dirname}/popup.js`, "utf8");

async function renderStatus({ enabled, fetchResult, refreshResult, refreshError, neverRespond = false }) {
  const elements = new Map();
  const events = [];
  for (const id of [
    "backendStatus",
    "extensionStatus",
    "extensionLinkStatus",
    "contextStatus",
    "toggle",
    "message",
  ]) {
    elements.set(id, {
      textContent: "",
      disabled: false,
      addEventListener() {},
    });
  }

  const context = vm.createContext({
    document: { getElementById: (id) => elements.get(id) },
    chrome: {
      storage: { local: { get: async () => ({ enabled }) } },
      runtime: {
        sendMessage: async (message) => {
          events.push(`message:${message.type}`);
          if (refreshError) throw refreshError;
          if (neverRespond) return new Promise(() => {});
          events.push("refresh-finished");
          return refreshResult;
        },
      },
    },
    fetch: async () => {
      events.push("status-fetch");
      if (fetchResult instanceof Error) throw fetchResult;
      return { ok: true, json: async () => fetchResult };
    },
    setTimeout,
    clearTimeout,
  });
  vm.runInContext(popupScript, context);
  await vm.runInContext("popupOpenRefresh", context);
  return {
    status: Object.fromEntries(
      ["backendStatus", "extensionStatus", "extensionLinkStatus", "contextStatus", "toggle"].map((id) => [
        id,
        elements.get(id).textContent,
      ]),
    ),
    events,
  };
}

(async () => {
  const connectedEnabledUnavailable = await renderStatus({
    enabled: true,
    refreshResult: { enabled: true, connectionStatus: "connected" },
    fetchResult: { backend: "connected", context_available: false },
  });
  assert.deepEqual(connectedEnabledUnavailable.status, {
    backendStatus: "Connected",
    extensionStatus: "Enabled",
    extensionLinkStatus: "Connected",
    contextStatus: "Unavailable",
    toggle: "Pause",
  });
  assert.deepEqual(connectedEnabledUnavailable.events, [
    "message:focusai-context-refresh",
    "refresh-finished",
    "status-fetch",
  ]);

  const disconnectedPausedUnavailable = await renderStatus({
    enabled: false,
    fetchResult: new Error("backend offline"),
  });
  assert.deepEqual(disconnectedPausedUnavailable.status, {
    backendStatus: "Disconnected",
    extensionStatus: "Paused",
    extensionLinkStatus: "Paused",
    contextStatus: "Unavailable",
    toggle: "Enable",
  });
  assert.deepEqual(disconnectedPausedUnavailable.events, [
    "message:focusai-context-refresh",
    "refresh-finished",
    "status-fetch",
  ]);

  const refreshFailsButBackendResponds = await renderStatus({
    enabled: true,
    refreshError: new Error("service worker unavailable"),
    fetchResult: { backend: "connected", context_available: false },
  });
  assert.equal(refreshFailsButBackendResponds.status.backendStatus, "Connected");
  assert.equal(refreshFailsButBackendResponds.status.extensionLinkStatus, "Unavailable");
  assert.equal(refreshFailsButBackendResponds.status.contextStatus, "Unavailable");
  assert.equal(refreshFailsButBackendResponds.events.at(-1), "status-fetch");

  const missingResponseSettles = await renderStatus({
    enabled: true,
    neverRespond: true,
    fetchResult: { backend: "connected", context_available: false },
  });
  assert.equal(missingResponseSettles.status.extensionLinkStatus, "Unavailable");
  assert.equal(missingResponseSettles.status.backendStatus, "Connected");
  assert.equal(missingResponseSettles.status.contextStatus, "Unavailable");

  const connectedAvailable = await renderStatus({
    enabled: true,
    refreshResult: { enabled: true, connectionStatus: "connected" },
    fetchResult: { backend: "connected", context_available: true },
  });
  assert.equal(connectedAvailable.status.contextStatus, "Available");
  for (const value of Object.values(connectedAvailable.status)) {
    assert.doesNotMatch(value, /github|https?:|title|token/i);
  }
  console.log("popup refresh and status tests passed");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
