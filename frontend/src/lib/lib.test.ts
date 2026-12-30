import assert from "node:assert/strict";
import { test } from "node:test";
import { formatCountdown, formatDuration, friendlyApp, secondsLeft } from "./format.ts";
import { distractionsOf, reasonFor, verdictOf, phoneStory } from "./score.ts";
import { darknessAt, lightAt, sceneMinute, sessionMinute, skyAt } from "./sky.ts";
import { placeCard, STOPS } from "./tour.ts";

test("durations read naturally", () => {
  assert.deepEqual([0, 59, 60, 3600, 3725, null].map(formatDuration), ["0s", "59s", "1m", "1h", "1h 2m", "0s"]);
  assert.deepEqual([-5, 65, 3600].map(formatCountdown), ["00:00", "01:05", "60:00"]);
});

test("a countdown never goes below zero or shows nonsense", () => {
  const ends = "2026-05-04T10:00:00";
  assert.equal(secondsLeft(ends, Date.parse(ends) - 1500), 2);
  assert.equal(secondsLeft(ends, Date.parse(ends) + 5000), 0);
  assert.equal(secondsLeft("not a date", 0), 0);
});

test("app names are friendly", () => {
  assert.deepEqual(["Code.exe", "spotify.exe", ""].map(friendlyApp), ["VS Code", "Spotify", "Unknown"]);
});

test("a score gives one plain verdict", () => {
  assert.deepEqual([100, 70, 69, 40, 39, 0, null].map(verdictOf), ["good", "good", "mixed", "mixed", "bad", "bad", "none"]);
});

test("the reason names what took the time", () => {
  const split = (focused: number, neutral: number, distracted: number) => ({ focused, neutral, distracted });
  const day = {
    totals: split(3600, 0, 1500), score: 71, talk: split(0, 0, 900), segments: [], longest_focus: 0, phone: 120,
    apps: [{ name: "code.exe", state: "focused" as const, seconds: 3600 }, { name: "steam.exe", state: "distracted" as const, seconds: 600 }],
  };
  assert.deepEqual(distractionsOf(day).map(({ name }) => name), ["Chit-chat", "Steam", "Phone"]);
  assert.equal(reasonFor(day), "1h of focus today. 25m was lost to distractions, mostly Chit-chat.");
  assert.match(reasonFor({ ...day, totals: split(60, 7200, 0), score: 50 }), /neutral, which is half marks/);
  assert.match(reasonFor({ ...day, score: null }), /after a minute/);
});

test("the sky has a valid colour every minute and joins up at midnight", () => {
  for (let minute = 0; minute < 1440; minute += 1) {
    for (const colour of Object.values(skyAt(minute))) assert.match(colour, /^#[0-9a-f]{6}$/);
    const { height, progress } = lightAt(minute);
    assert.ok(height >= -1e-9 && height <= 1 && progress >= 0 && progress <= 1, `minute ${minute}`);
  }
  assert.deepEqual(skyAt(0), skyAt(1440));
});

test("nights are dark and the sun is up at noon", () => {
  assert.deepEqual([0, 720, 1300].map(darknessAt), [1, 0, 1]);
  assert.equal(lightAt(720).isSun, true);
  assert.equal(lightAt(60).isSun, false);
});

test("the sun climbs during a focus session", () => {
  assert.ok(lightAt(sessionMinute(true, 0)).height < lightAt(sessionMinute(true, 0.5)).height);
  assert.ok(lightAt(sessionMinute(true, 0.5)).height < lightAt(sessionMinute(true, 1)).height);
  assert.equal(sceneMinute("auto", new Date(2026, 4, 4, 9, 30)), 570);
});

test("the tour card sits beside its subject and stays in the window", () => {
  const card = { width: 360, height: 240 };
  const view = { width: 1320, height: 880 };
  const spots = {
    left: { x: 250, y: 300, width: 400, height: 200 },
    right: { x: 850, y: 160, width: 420, height: 420 },
    corner: { x: 1270, y: 0, width: 46, height: 34 },
    wide: { x: 240, y: 200, width: 1040, height: 150 },
    everything: { x: 0, y: 0, width: 1320, height: 880 },
  };
  assert.deepEqual(placeCard(spots.left, card, view), { x: 678, y: 280 });
  assert.equal(placeCard(spots.right, card, view).x, 850 - 28 - 360);
  assert.equal(placeCard(spots.wide, card, view).y, 200 + 150 + 28);
  for (const window of [view, { width: 420, height: 560 }]) {
    for (const spot of [...Object.values(spots), null]) {
      const { x, y } = placeCard(spot, card, window);
      assert.ok(x >= 18 && y >= 18 && x + card.width <= window.width - 18 && y + card.height <= window.height - 18);
    }
  }
});

test("every tour stop is on a page that exists", () => {
  const pages = ["today", "focus", "coach", "insights", "categories", "phone", "settings"];
  assert.ok(STOPS.every((stop) => pages.includes(stop.page)));
});

test("the phone's day is told plainly", () => {
  const app = (name: string, state: "focused" | "distracted", seconds: number) => ({ package: name, name, state, seconds });
  const phone = {
    totals: { focused: 1800, neutral: 120, distracted: 2400 }, score: 43, segments: [], visits: [], beside_pc: 840,
    apps: [app("Instagram", "distracted", 2400), app("Gmail", "focused", 1800)], focus_seconds: 0, focus_opens: 0, focus_sessions: 0,
  };
  assert.equal(phoneStory(phone), "You used your phone for 1h 12m today. 30m was work, mostly Gmail, and 40m was distracting, mostly Instagram. You were using this PC during 14m of it.");
  assert.equal(phoneStory({ ...phone, totals: { focused: 0, neutral: 20, distracted: 0 } }), "You have hardly touched your phone today.");
});
