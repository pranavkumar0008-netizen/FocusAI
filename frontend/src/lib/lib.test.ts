import assert from "node:assert/strict";
import { test } from "node:test";
import { formatCountdown, formatDuration, friendlyApp, greeting, secondsLeft } from "./format.ts";
import { darknessAt, lightAt, sceneMinute, sessionMinute, skyAt } from "./sky.ts";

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

test("apps and greetings are friendly", () => {
  assert.deepEqual(["Code.exe", "spotify.exe", ""].map(friendlyApp), ["VS Code", "Spotify", "Unknown"]);
  assert.deepEqual([2, 9, 14, 20].map(greeting), ["Good night", "Good morning", "Good afternoon", "Good evening"]);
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
