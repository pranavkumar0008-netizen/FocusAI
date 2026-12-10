const API_STATUS = "http://127.0.0.1:5000/api/browser-context";
const backendStatus = document.getElementById("backendStatus");
const extensionStatus = document.getElementById("extensionStatus");
const extensionLinkStatus = document.getElementById("extensionLinkStatus");
const contextStatus = document.getElementById("contextStatus");
const toggleButton = document.getElementById("toggle");
const messageElement = document.getElementById("message");
const REFRESH_TIMEOUT_MS = 2000;

async function refresh(syncActiveTab = false) {
  const stored = await chrome.storage.local.get({ enabled: false });
  toggleButton.textContent = stored.enabled ? "Pause" : "Enable";
  extensionStatus.textContent = stored.enabled ? "Enabled" : "Paused";

  let refreshResult = null;
  let refreshFailed = false;
  if (syncActiveTab) {
    let timeoutId;
    try {
      refreshResult = await Promise.race([
        chrome.runtime.sendMessage({ type: "focusai-context-refresh" }),
        new Promise((resolve) => {
          timeoutId = setTimeout(() => resolve(null), REFRESH_TIMEOUT_MS);
        }),
      ]);
      refreshFailed = !refreshResult || typeof refreshResult.connectionStatus !== "string";
    } catch {
      refreshFailed = true;
    } finally {
      clearTimeout(timeoutId);
    }
  }

  if (!stored.enabled) {
    extensionLinkStatus.textContent = "Paused";
  } else if (refreshFailed) {
    extensionLinkStatus.textContent = "Unavailable";
  } else if (syncActiveTab) {
    extensionLinkStatus.textContent = refreshResult.connectionStatus === "connected"
      ? "Connected"
      : "Disconnected";
  } else {
    extensionLinkStatus.textContent = "Not checked";
  }

  // Query after any requested worker refresh to show its latest stored context.
  try {
    const response = await fetch(API_STATUS, { credentials: "omit" });
    if (!response.ok) throw new Error("offline");
    const status = await response.json();
    backendStatus.textContent = status.backend === "connected" ? "Connected" : "Disconnected";
    contextStatus.textContent = status.backend === "connected" && status.context_available
      ? "Available"
      : "Unavailable";
  } catch {
    backendStatus.textContent = "Disconnected";
    contextStatus.textContent = "Unavailable";
  }
}

toggleButton.addEventListener("click", async () => {
  const current = await chrome.storage.local.get({ enabled: false });
  toggleButton.disabled = true;
  messageElement.textContent = "";
  try {
    await chrome.runtime.sendMessage({
      type: "focusai-context-toggle",
      enabled: !current.enabled,
    });
    await refresh(!current.enabled);
  } catch {
    messageElement.textContent = "Could not reach the FocusAI extension service.";
  } finally {
    toggleButton.disabled = false;
  }
});

const popupOpenRefresh = refresh(true);
