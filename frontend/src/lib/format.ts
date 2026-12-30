import type { State } from "../bindings/State";

export function formatDuration(seconds: number | null | undefined) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  if (total < 60) return `${total}s`;
  const minutes = Math.floor(total / 60);
  if (minutes < 60) return `${minutes}m`;
  const rest = minutes % 60;
  return rest ? `${Math.floor(minutes / 60)}h ${rest}m` : `${minutes / 60}h`;
}

export function formatCountdown(seconds: number) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}

export function secondsLeft(endsAt: string, now: number) {
  return Math.max(0, Math.ceil((Date.parse(endsAt) - now) / 1000)) || 0;
}

export const formatClock = (value: string | Date) =>
  new Date(value).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

export const formatDateTime = (value: string | null) =>
  value
    ? new Date(value).toLocaleString([], { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })
    : "Never";

export function greeting(hour: number) {
  if (hour < 5) return "Good night";
  if (hour < 12) return "Good morning";
  return hour < 17 ? "Good afternoon" : "Good evening";
}

const KNOWN_APPS: Record<string, string> = {
  code: "VS Code", msedge: "Edge", winword: "Word", powerpnt: "PowerPoint", chrome: "Chrome",
  excel: "Excel", explorer: "File Explorer", windowsterminal: "Terminal", focusai: "FocusAI",
};

export function friendlyApp(process: string) {
  const name = process.replace(/\.exe$/i, "");
  return KNOWN_APPS[name.toLowerCase()] ?? (name ? name[0]!.toUpperCase() + name.slice(1) : "Unknown");
}

export const STATES: State[] = ["focused", "neutral", "distracted"];
export const STATE_LABELS: Record<State, string> = { focused: "Focus", neutral: "Neutral", distracted: "Distracting" };
export const STATE_OPTIONS = STATES.map((value) => ({ value, label: STATE_LABELS[value] }));

export const plural = (count: number, one: string, many = `${one}s`) => `${count} ${count === 1 ? one : many}`;
