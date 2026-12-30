/** The sky through one day. Colours between two moments are blended. */

export const SKY_LAYERS = ["sky1", "sky2", "sky3", "hill1", "hill2", "hill3", "hill4", "cloud"] as const;
export type SkyColours = Record<(typeof SKY_LAYERS)[number], string>;

type Moment = [minute: number, ...colours: string[]];

const NIGHT = ["#050818", "#0f1740", "#2b3673", "#1d2759", "#141c47", "#0c1233", "#070b22", "#3a4680"];
const DAWN = ["#1f2356", "#6b4887", "#ec937b", "#7d5078", "#573c6b", "#362653", "#1d1738", "#f0a88f"];
const MORNING = ["#1c4f8c", "#4d83b4", "#dcb08f", "#4f7f95", "#356579", "#1f485b", "#102d3d", "#f4d9c2"];
const DAY = ["#0d4279", "#2470a8", "#6fb0c8", "#3c8791", "#256773", "#154856", "#0b2d39", "#d9edf2"];
const GOLDEN = ["#28407e", "#8a5f8c", "#f0a262", "#80587a", "#5a3f68", "#382a50", "#1e1835", "#f7bd87"];
const DUSK = ["#171b4b", "#6d366c", "#e5714f", "#6b3862", "#482850", "#2b1b3e", "#171029", "#d97b70"];

const MOMENTS: Moment[] = [
  [0, ...NIGHT], [290, ...NIGHT], [370, ...DAWN], [470, ...MORNING], [600, ...DAY], [930, ...DAY],
  [1050, ...GOLDEN], [1125, ...DUSK], [1210, ...NIGHT], [1440, ...NIGHT],
];

const channels = (hex: string) => [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16));

function blend(from: string, to: string, amount: number) {
  const end = channels(to);
  const mixed = channels(from).map((value, index) => Math.round(value + (end[index]! - value) * amount));
  return `#${mixed.map((value) => value.toString(16).padStart(2, "0")).join("")}`;
}

export function skyAt(minute: number): SkyColours {
  const at = ((minute % 1440) + 1440) % 1440;
  const next = Math.max(1, MOMENTS.findIndex(([start]) => start > at));
  const [start, ...from] = MOMENTS[next - 1]!;
  const [end, ...to] = MOMENTS[next]!;
  const amount = (at - start) / (end - start);
  return Object.fromEntries(
    SKY_LAYERS.map((layer, index) => [layer, blend(from[index]!, to[index]!, amount)]),
  ) as SkyColours;
}

/** How dark it is, from 0 in daylight to 1 at night. */
export function darknessAt(minute: number) {
  const fade = (value: number) => Math.min(1, Math.max(0, value));
  return minute < 720 ? fade((400 - minute) / 90) : fade((minute - 1110) / 90);
}

/** Height of the sun or moon: 0 at the horizon, 1 at its highest. */
export function lightAt(minute: number) {
  const [rise, set] = [330, 1140];
  const isSun = minute >= rise && minute <= set;
  const length = isSun ? set - rise : 1440 - set + rise;
  const passed = isSun ? minute - rise : (minute - set + 1440) % 1440;
  const progress = passed / length;
  return { isSun, progress, height: Math.sin(progress * Math.PI) };
}

export type Scene = "auto" | "dawn" | "day" | "dusk" | "night";
const SCENE_MINUTES: Record<Exclude<Scene, "auto">, number> = { dawn: 385, day: 690, dusk: 1105, night: 1400 };
export const SCENES: { value: Scene; label: string }[] = [
  { value: "auto", label: "Follow the time" }, { value: "dawn", label: "Dawn" }, { value: "day", label: "Day" },
  { value: "dusk", label: "Dusk" }, { value: "night", label: "Night" },
];

export const sceneMinute = (scene: Scene, now: Date) =>
  scene === "auto" ? now.getHours() * 60 + now.getMinutes() : SCENE_MINUTES[scene];

/** During focus the sun climbs from dawn to midday; a break is an evening. */
export const sessionMinute = (isFocus: boolean, progress: number) =>
  isFocus ? 372 + progress * 330 : 1060 + progress * 90;
