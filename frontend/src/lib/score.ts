import type { Day } from "../bindings/Day";
import type { Mode } from "../bindings/Mode";
import type { State } from "../bindings/State";
import { formatDuration, friendlyApp } from "./format.ts";

export type Verdict = "good" | "mixed" | "bad" | "none";

/** One plain answer to "is this person on track?". */
export function verdictOf(score: number | null | undefined): Verdict {
  if (score == null) return "none";
  return score >= 70 ? "good" : score >= 40 ? "mixed" : "bad";
}

export const VERDICTS: Record<Verdict, string> = { good: "On track", mixed: "Drifting", bad: "Distracted", none: "No score yet" };

export const MODES: { value: Mode; label: string; text: string }[] = [
  { value: "apps", label: "Without voice", text: "Score from the apps you use" },
  { value: "both", label: "With voice", text: "Score from apps and conversation" },
  { value: "voice", label: "Voice only", text: "Score from conversation alone" },
];

/** Time in apps, conversations and on the phone that pulled attention away, longest first. */
export function distractionsOf(day: Day["pc"]) {
  const apps = day.apps.filter((app) => app.state === "distracted").map((app) => ({ name: friendlyApp(app.name), seconds: app.seconds }));
  return [...apps, { name: "Chit-chat", seconds: day.talk.distracted }, { name: "Phone", seconds: day.phone }]
    .filter((item) => item.seconds >= 60).sort((a, b) => b.seconds - a.seconds);
}

/** Why today's score is what it is, in a sentence or two. */
export function reasonFor(day: Day["pc"] | null) {
  if (!day) return "Looking at today.";
  const { focused, neutral, distracted } = day.totals;
  if (day.score === null) return "The score appears after a minute of activity.";
  const [worst] = distractionsOf(day);
  if (neutral > focused && neutral > distracted) {
    return `${formatDuration(neutral)} went to apps that count as neutral, which is half marks. Sort them in Apps & sites for a fairer score.`;
  }
  const lost = distracted < 60 ? "Almost no time was lost to distractions." : `${formatDuration(distracted)} was lost to distractions${worst ? `, mostly ${worst.name}` : ""}.`;
  return `${formatDuration(focused)} of focus today. ${lost}`;
}

/** Whether the phone was used today, and what for, in a few plain sentences. */
export function phoneStory(phone: Day["phone"]) {
  const { focused, neutral, distracted } = phone.totals;
  const total = focused + neutral + distracted;
  if (total < 60) return "You have hardly touched your phone today.";
  const mostly = (state: State) => {
    const app = phone.apps.find((item) => item.state === state);
    return app ? `, mostly ${app.name}` : "";
  };
  const parts = [
    ...(focused >= 60 ? [`${formatDuration(focused)} was work${mostly("focused")}`] : []),
    ...(distracted >= 60 ? [`${formatDuration(distracted)} was distracting${mostly("distracted")}`] : []),
  ];
  const beside = phone.beside_pc >= 60 ? ` You were using this PC during ${formatDuration(phone.beside_pc)} of it.` : "";
  return `You used your phone for ${formatDuration(total)} today.${parts.length ? ` ${parts.join(", and ")}.` : ""}${beside}`;
}
