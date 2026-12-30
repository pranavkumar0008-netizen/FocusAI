export function formatDuration(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  if (total < 60) return `${total}s`;
  const minutes = Math.floor(total / 60);
  if (minutes < 60) return `${minutes}m`;
  const rest = minutes % 60;
  return rest ? `${Math.floor(minutes / 60)}h ${rest}m` : `${minutes / 60}h`;
}

export function formatCountdown(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}

export function formatClock(value) {
  const date = new Date(value);
  return value && !Number.isNaN(date.getTime())
    ? date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
    : "--";
}

export function formatDateTime(value) {
  const date = new Date(value);
  return value && !Number.isNaN(date.getTime())
    ? date.toLocaleString([], { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })
    : "Never";
}

export function greeting(hour = new Date().getHours()) {
  if (hour < 5) return "Good night";
  if (hour < 12) return "Good morning";
  return hour < 17 ? "Good afternoon" : "Good evening";
}

export function friendlyApp(process) {
  const name = String(process || "").replace(/\.exe$/i, "");
  const known = {
    code: "VS Code", msedge: "Edge", winword: "Word", powerpnt: "PowerPoint",
    chrome: "Chrome", excel: "Excel", explorer: "File Explorer",
  };
  return known[name.toLowerCase()] || (name ? name[0].toUpperCase() + name.slice(1) : "Unknown");
}

export const STATE_LABELS = { focused: "Focus", neutral: "Neutral", distracted: "Distracting" };

export const CATEGORY_OPTIONS = Object.entries(STATE_LABELS)
  .map(([value, label]) => ({ value, label }));
