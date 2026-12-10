const API_BASE = "http://127.0.0.1:5000/api/browser-context";
const HEARTBEAT_ALARM = "focusai-browser-context-heartbeat";
const DEFAULT_SETTINGS = {
  enabled: false,
  pairingToken: "",
  connectionStatus: "disconnected",
};

let syncGeneration = 0;
let syncInProgress = false;
let syncPending = false;
let actionQueue = Promise.resolve();

async function settings() {
  return chrome.storage.local.get(DEFAULT_SETTINGS);
}

async function setConnectionStatus(status) {
  await chrome.storage.local.set({ connectionStatus: status });
}

function enqueueAction(action) {
  const result = actionQueue.then(action, action);
  actionQueue = result.catch(() => {});
  return result;
}

async function pairIfNeeded(force = false) {
  const current = await settings();
  if (current.pairingToken && !force) return current.pairingToken;

  const response = await fetch(`${API_BASE}/pair`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
    credentials: "omit",
  });
  if (!response.ok) throw new Error("FocusAI pairing failed.");
  const result = await response.json();
  if (!result.paired || typeof result.pairing_token !== "string") {
    throw new Error("FocusAI pairing failed.");
  }
  await chrome.storage.local.set({ pairingToken: result.pairing_token });
  return result.pairing_token;
}

async function postAction(action, token) {
  return fetch(`${API_BASE}/revision`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ action }),
    credentials: "omit",
  });
}

async function requestRevision(action, pairIfMissing = false) {
  let current = await settings();
  if (!current.pairingToken) {
    if (!pairIfMissing) return null;
    await pairIfNeeded();
    current = await settings();
  }

  let response = await postAction(action, current.pairingToken);
  if (response.status === 401 && pairIfMissing) {
    await chrome.storage.local.remove("pairingToken");
    const token = await pairIfNeeded(true);
    response = await postAction(action, token);
  }
  if (!response.ok) throw new Error("FocusAI browser context is unavailable.");
  await setConnectionStatus("connected");
  return response.json();
}

async function clearContext(pairIfMissing = false) {
  return enqueueAction(async () => {
    const result = await requestRevision("clear", pairIfMissing);
    if (result === null) return;
  });
}

async function clearContextWhenInactive() {
  return enqueueAction(async () => {
    const current = await settings();
    if (current.enabled || current.pairingToken) {
      await requestRevision("clear", Boolean(current.enabled));
    }
  });
}

async function isCurrentSync(generation, windowId) {
  const current = await settings();
  if (generation !== syncGeneration || !current.enabled) return false;
  const focusedWindow = await chrome.windows.getLastFocused();
  return Boolean(
    generation === syncGeneration &&
    focusedWindow?.focused &&
    focusedWindow.id === windowId
  );
}

async function sendContext(payload, generation, windowId) {
  return enqueueAction(async () => {
    if (!(await isCurrentSync(generation, windowId))) return;
    let token = (await settings()).pairingToken;
    if (!token) token = await pairIfNeeded();
    if (!(await isCurrentSync(generation, windowId))) return;

    let revisionResponse = await postAction("update", token);
    if (revisionResponse.status === 401) {
      await chrome.storage.local.remove("pairingToken");
      token = await pairIfNeeded(true);
      if (!(await isCurrentSync(generation, windowId))) return;
      revisionResponse = await postAction("update", token);
    }
    if (!revisionResponse.ok) throw new Error("FocusAI browser context is unavailable.");
    const revisionResult = await revisionResponse.json();

    // Recheck immediately before posting context. The backend revision and the
    // serialized action queue ensure a later clear cannot be undone by this
    // request if the update was already sent.
    if (!(await isCurrentSync(generation, windowId))) return;
    const response = await fetch(API_BASE, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ ...payload, revision: revisionResult.revision }),
      credentials: "omit",
    });
    if (response.status === 401) throw new Error("FocusAI extension pairing expired.");
    if (response.status === 409) return;
    if (!response.ok) throw new Error("FocusAI browser context is unavailable.");
    await setConnectionStatus("connected");
  });
}

async function syncActiveTab() {
  if (syncInProgress) {
    syncPending = true;
    return;
  }
  syncInProgress = true;
  const generation = syncGeneration;
  try {
    const current = await settings();
    if (!current.enabled || generation !== syncGeneration) return;

    const focusedWindow = await chrome.windows.getLastFocused();
    if (!focusedWindow?.focused) {
      if (generation === syncGeneration) await clearContext();
      return;
    }

    const tabs = await chrome.tabs.query({ active: true, windowId: focusedWindow.id });
    if (!(await isCurrentSync(generation, focusedWindow.id))) return;
    const tab = tabs[0];
    if (!tab || typeof tab.url !== "string") {
      if (await isCurrentSync(generation, focusedWindow.id)) await clearContext();
      return;
    }

    // Chrome exposes the active tab's incognito flag with the existing tabs
    // permission. Never parse or publish its URL; clear any normal-tab context.
    if (tab.incognito === true) {
      if (await isCurrentSync(generation, focusedWindow.id)) await clearContext();
      return;
    }

    let domain;
    try {
      const parsed = new URL(tab.url);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
        if (await isCurrentSync(generation, focusedWindow.id)) await clearContext();
        return;
      }
      domain = parsed.hostname.toLowerCase().replace(/^www\./, "");
    } catch {
      if (await isCurrentSync(generation, focusedWindow.id)) await clearContext();
      return;
    }

    if (await isCurrentSync(generation, focusedWindow.id)) {
      await sendContext({ browser: "chrome", url: `https://${domain}` }, generation, focusedWindow.id);
    }
  } catch {
    await setConnectionStatus("disconnected");
  } finally {
    syncInProgress = false;
    if (syncPending) {
      syncPending = false;
      syncActiveTab();
    }
  }
}

async function setEnabled(enabled) {
  const nextEnabled = Boolean(enabled);
  if (!nextEnabled) syncGeneration += 1;
  await chrome.storage.local.set({ enabled: nextEnabled });
  if (nextEnabled) {
    await chrome.alarms.create(HEARTBEAT_ALARM, { periodInMinutes: 0.5 });
    await syncActiveTab();
  } else {
    await chrome.alarms.clear(HEARTBEAT_ALARM);
    try {
      await clearContext(true);
    } catch {
      await setConnectionStatus("disconnected");
    }
  }
  return settings();
}

chrome.runtime.onInstalled.addListener(async () => {
  const current = await chrome.storage.local.get("enabled");
  if (typeof current.enabled !== "boolean") {
    await chrome.storage.local.set(DEFAULT_SETTINGS);
  }
});

chrome.runtime.onStartup.addListener(syncActiveTab);
chrome.tabs.onActivated.addListener(syncActiveTab);
chrome.tabs.onUpdated.addListener((_tabId, changeInfo) => {
  if (changeInfo.url || changeInfo.status === "complete") syncActiveTab();
});
chrome.windows.onFocusChanged.addListener((windowId) => {
  if (windowId === chrome.windows.WINDOW_ID_NONE) {
    syncGeneration += 1;
    clearContextWhenInactive().catch(() => setConnectionStatus("disconnected"));
  } else {
    syncActiveTab();
  }
});
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === HEARTBEAT_ALARM) syncActiveTab();
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message?.type === "focusai-context-toggle") {
    setEnabled(message.enabled)
      .then((current) => sendResponse({
        enabled: current.enabled,
        connectionStatus: current.connectionStatus,
      }))
      .catch(async () => {
        await setConnectionStatus("disconnected");
        sendResponse({ enabled: Boolean(message.enabled), connectionStatus: "disconnected" });
      });
    return true;
  }
  if (message?.type === "focusai-context-refresh") {
    syncActiveTab().then(() => settings()).then((current) => sendResponse({
      enabled: current.enabled,
      connectionStatus: current.connectionStatus,
    }));
    return true;
  }
  return false;
});
