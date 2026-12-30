export type Theme = "system" | "light" | "dark";
export type Motion = "system" | "on" | "off";

export const THEMES: { value: Theme; label: string }[] = [
  { value: "system", label: "Match Windows" }, { value: "light", label: "Light" }, { value: "dark", label: "Dark" },
];
export const MOTIONS: { value: Motion; label: string }[] = [
  { value: "system", label: "Match Windows" }, { value: "on", label: "On" }, { value: "off", label: "Off" },
];
