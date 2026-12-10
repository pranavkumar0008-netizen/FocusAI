import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";

const workerSource = await readFile(new URL("./service_worker.js", import.meta.url), "utf8");

async function makeWorker(initialTab) {
  const listeners = {};
  const calls = [];
  const storage = {
    enabled: true,
    pairingToken: "test-pairing-token",
    connectionStatus: "connected",
  };
  let tab = initialTab;
  let revision = 0;
  const event = (name) => ({ addListener: (callback) => { listeners[name] = callback; } });
  const chrome = {
    storage: { local: {
      get: async (defaults) => ({ ...defaults, ...storage }),
      set: async (values) => Object.assign(storage, values),
      remove: async (key) => { delete storage[key]; },
    } },
    windows: {
      WINDOW_ID_NONE: -1,
      getLastFocused: async () => ({ focused: true, id: 7 }),
      onFocusChanged: event("focusChanged"),
    },
    tabs: {
      query: async () => [tab],
      onActivated: event("activated"),
      onUpdated: event("updated"),
    },
    runtime: {
      onInstalled: event("installed"),
      onStartup: event("startup"),
      onMessage: event("message"),
    },
    alarms: { create: async () => {}, clear: async () => {}, onAlarm: event("alarm") },
  };
  const fetch = async (url, options = {}) => {
    const body = options.body ? JSON.parse(options.body) : {};
    calls.push({ url, body });
    if (url.endsWith("/revision")) {
      if (body.action === "update") revision += 1;
      return { ok: true, status: 200, json: async () => ({ revision: ++revision }) };
    }
    if (url === "http://127.0.0.1:5000/api/browser-context") {
      return { ok: true, status: 200, json: async () => ({}) };
    }
    throw new Error(`Unexpected endpoint ${url}`);
  };
  vm.runInNewContext(workerSource, { chrome, fetch, URL, Boolean, Promise, Error });
  const synchronize = async (nextTab = tab) => {
    tab = nextTab;
    await listeners.activated({});
    for (let count = 0; count < 20; count += 1) await new Promise((resolve) => setTimeout(resolve, 0));
  };
  return { calls, synchronize };
}

test("normal tab sends its normalized domain", async () => {
  const worker = await makeWorker({ url: "https://www.Example.com/path?q=private", incognito: false });
  await worker.synchronize();
  const context = worker.calls.find((call) => call.url.endsWith("/api/browser-context"));
  assert.deepEqual(context.body, { browser: "chrome", url: "https://example.com", revision: 2 });
});

test("incognito tab sends no domain", async () => {
  const worker = await makeWorker({ url: "https://private.example/path", incognito: true });
  await worker.synchronize();
  assert.equal(worker.calls.some((call) => call.url.endsWith("/api/browser-context")), false);
  assert.equal(worker.calls.some((call) => call.body.action === "update"), false);
});

test("switching from a normal tab to incognito clears published context", async () => {
  const worker = await makeWorker({ url: "https://work.example", incognito: false });
  await worker.synchronize();
  const priorContextCount = worker.calls.filter((call) => call.url.endsWith("/api/browser-context")).length;
  await worker.synchronize({ url: "https://private.example", incognito: true });
  assert.equal(worker.calls.filter((call) => call.url.endsWith("/api/browser-context")).length, priorContextCount);
  assert.equal(worker.calls.at(-1).body.action, "clear");
  assert.equal(worker.calls.some((call) => JSON.stringify(call.body).includes("private.example")), false);
});

test("switching back to a normal tab resumes domain updates", async () => {
  const worker = await makeWorker({ url: "https://work.example", incognito: false });
  await worker.synchronize();
  await worker.synchronize({ url: "https://private.example", incognito: true });
  const before = worker.calls.filter((call) => call.url.endsWith("/api/browser-context")).length;
  await worker.synchronize({ url: "https://www.return.example/page", incognito: false });
  const contexts = worker.calls.filter((call) => call.url.endsWith("/api/browser-context"));
  assert.equal(contexts.length, before + 1);
  assert.equal(contexts.at(-1).body.url, "https://return.example");
});
