export function parseDataExport(text) {
  let payload;
  try {
    payload = JSON.parse(text);
  } catch {
    throw new Error("The export response was not valid JSON.");
  }

  const activityRecords = payload?.data?.activity_records;
  const userSessions = payload?.data?.user_sessions;
  if (
    payload?.format !== "focusai-privacy-export" ||
    payload?.format_version !== 1 ||
    typeof payload?.exported_at !== "string" ||
    !Number.isFinite(Date.parse(payload.exported_at)) ||
    !Array.isArray(activityRecords) ||
    !Array.isArray(userSessions) ||
    payload.empty !== (activityRecords.length === 0 && userSessions.length === 0)
  ) {
    throw new Error("FocusAI received an incomplete data export.");
  }
  return payload;
}

export function getExportFilename(contentDisposition) {
  const match = contentDisposition?.match(/filename="?([^";]+)"?/i);
  const candidate = match?.[1]?.trim();
  return candidate && /^[a-zA-Z0-9._-]+$/.test(candidate)
    ? candidate
    : "focusai-data-export.json";
}

export function downloadDataExport(text, filename) {
  const blob = new Blob([text], { type: "application/json" });
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 0);
}
