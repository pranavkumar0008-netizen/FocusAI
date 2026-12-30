export interface Stop {
  page: string;
  /** What to light up on that page. */
  target: string;
  title: string;
  text: string;
  legend?: boolean;
  round?: boolean;
}

export const STOPS: Stop[] = [
  {
    page: "today", target: ".score-ring", title: "On track, or distracted", round: true,
    text: "The focus score runs from 0 to 100. 70 or more is on track, 40 to 69 is drifting, and less is distracted. During a session it shows that session.",
  },
  {
    page: "today", target: ".now-badge", title: "What counts right now",
    text: "FocusAI sorts the app you are using into focus, neutral or distracting. When it gets one wrong, choose \"Not right?\" here and it remembers.",
  },
  {
    page: "today", target: ".hero-copy > .controls", title: "Start a focus session",
    text: "Pick a length and what to judge it by: your apps, your conversation, or both. In a voice session, work talk counts as focus and chit-chat as distracted. No words are saved.",
  },
  {
    page: "focus", target: ".dial", title: "Your day, like a clock", legend: true, round: true,
    text: "Noon is at the top and midnight at the bottom. The white dot is now. The outer ring is this PC, and the thin inner ring is your phone if you connect one.",
  },
  {
    page: "coach", target: "main .card", title: "Ask why, and what to do",
    text: "The coach looks at your apps, conversations and sessions together, sums up how it is going, and suggests what to change first. It is ready after 15 minutes of activity.",
  },
  {
    page: "categories", target: ".rule-form", title: "Teach it your apps",
    text: "YouTube might be study for you, or a distraction. Add any app or website and choose what it means. Past activity updates too.",
  },
  {
    page: "insights", target: "main .card", title: "Watch your patterns",
    text: "This page starts empty and fills as you use the PC. After a few days it shows your best hours and where your time goes.",
  },
  {
    page: "today", target: ".titlebar .close", title: "Closing is not quitting",
    text: "FocusAI keeps working in the tray, next to the Windows clock. Right-click its icon there to pause or quit. Settings can show you this tour again.",
  },
];

export interface Box { x: number; y: number; width: number; height: number }
type Size = Pick<Box, "width" | "height">;

const GAP = 28;
const EDGE = 18;
const between = (value: number, low: number, high: number) => Math.max(low, Math.min(value, high));

/** Put the card beside what it describes, on the first side with room. */
export function placeCard(target: Box | null, card: Size, view: Size) {
  const furthest = { x: Math.max(EDGE, view.width - card.width - EDGE), y: Math.max(EDGE, view.height - card.height - EDGE) };
  const at = (x: number, y: number) => ({ x: Math.round(between(x, EDGE, furthest.x)), y: Math.round(between(y, EDGE, furthest.y)) });
  if (!target) return at((view.width - card.width) / 2, (view.height - card.height) / 2);

  const middle = { x: target.x + (target.width - card.width) / 2, y: target.y + (target.height - card.height) / 2 };
  const right = target.x + target.width + GAP;
  const left = target.x - GAP - card.width;
  const below = target.y + target.height + GAP;
  const above = target.y - GAP - card.height;
  if (right <= furthest.x) return at(right, middle.y);
  if (left >= EDGE) return at(left, middle.y);
  if (below <= furthest.y) return at(middle.x, below);
  if (above >= EDGE) return at(middle.x, above);
  // It fills the window, so cover the part least likely to matter.
  return at(furthest.x, furthest.y);
}
