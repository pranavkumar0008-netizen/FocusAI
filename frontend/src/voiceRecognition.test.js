import assert from "node:assert/strict";
import test from "node:test";

import {
  DEFAULT_VOICE_LANG,
  getSpeechRecognitionInfo,
  getVoiceErrorMessage,
  resolveSpeechRecognitionConfig,
  shouldFallbackToBrowserRecognition,
} from "./voiceRecognition.js";

test("returns null when browser has no SpeechRecognition constructor", () => {
  assert.equal(getSpeechRecognitionInfo({}), null);
  assert.equal(getSpeechRecognitionInfo(null), null);
});

test("detects webkitSpeechRecognition without processLocally as browser mode", async () => {
  class FakeWebkitSpeechRecognition {}

  const info = getSpeechRecognitionInfo({
    webkitSpeechRecognition: FakeWebkitSpeechRecognition,
  });

  assert.equal(info.SpeechRecognition, FakeWebkitSpeechRecognition);
  assert.equal(info.supportsLocalProcessing, false);

  const config = await resolveSpeechRecognitionConfig(info);
  assert.deepEqual(config, {
    mode: "browser",
    processLocally: false,
    lang: DEFAULT_VOICE_LANG,
  });
});

test("prefers available local en-IN before en-US", async () => {
  class FakeSpeechRecognition {
    static async available({ langs }) {
      return langs[0] === "en-IN" ? "available" : "unavailable";
    }
  }
  Object.defineProperty(FakeSpeechRecognition.prototype, "processLocally", {
    value: false,
    writable: true,
    configurable: true,
  });

  const info = getSpeechRecognitionInfo({ SpeechRecognition: FakeSpeechRecognition });
  const config = await resolveSpeechRecognitionConfig(info);

  assert.deepEqual(config, {
    mode: "local",
    processLocally: true,
    lang: "en-IN",
  });
});

test("falls back to available local en-US when en-IN is unavailable locally", async () => {
  class FakeSpeechRecognition {
    static async available({ langs }) {
      return langs[0] === "en-US" ? "available" : "unavailable";
    }
  }
  Object.defineProperty(FakeSpeechRecognition.prototype, "processLocally", {
    value: false,
    writable: true,
    configurable: true,
  });

  const info = getSpeechRecognitionInfo({ SpeechRecognition: FakeSpeechRecognition });
  const config = await resolveSpeechRecognitionConfig(info);

  assert.deepEqual(config, {
    mode: "local",
    processLocally: true,
    lang: "en-US",
  });
});

test("falls back to browser mode when no local language pack is installed", async () => {
  class FakeSpeechRecognition {
    static async available() {
      return "downloadable";
    }
  }
  Object.defineProperty(FakeSpeechRecognition.prototype, "processLocally", {
    value: false,
    writable: true,
    configurable: true,
  });

  const info = getSpeechRecognitionInfo({ SpeechRecognition: FakeSpeechRecognition });
  const config = await resolveSpeechRecognitionConfig(info);

  assert.deepEqual(config, {
    mode: "browser",
    processLocally: false,
    lang: "en-IN",
  });
});

test("falls back to browser mode when available() throws", async () => {
  class FakeSpeechRecognition {
    static async available() {
      throw new Error("policy blocked");
    }
  }
  Object.defineProperty(FakeSpeechRecognition.prototype, "processLocally", {
    value: false,
    writable: true,
    configurable: true,
  });

  const info = getSpeechRecognitionInfo({ SpeechRecognition: FakeSpeechRecognition });
  const config = await resolveSpeechRecognitionConfig(info);

  assert.deepEqual(config, {
    mode: "browser",
    processLocally: false,
    lang: "en-IN",
  });
});

test("tries local mode first when processLocally exists without available()", async () => {
  class FakeSpeechRecognition {}
  Object.defineProperty(FakeSpeechRecognition.prototype, "processLocally", {
    value: false,
    writable: true,
    configurable: true,
  });

  const info = getSpeechRecognitionInfo({ SpeechRecognition: FakeSpeechRecognition });
  const config = await resolveSpeechRecognitionConfig(info);

  assert.deepEqual(config, {
    mode: "local",
    processLocally: true,
    lang: "en-IN",
  });
  assert.equal(shouldFallbackToBrowserRecognition(config, "language-not-supported"), true);
  assert.equal(shouldFallbackToBrowserRecognition(config, "service-not-allowed"), true);
  assert.equal(shouldFallbackToBrowserRecognition(config, "not-allowed"), false);
  assert.equal(
    shouldFallbackToBrowserRecognition({ mode: "browser", processLocally: false, lang: "en-IN" }, "language-not-supported"),
    false,
  );
});

test("maps network and permission errors clearly", () => {
  assert.match(getVoiceErrorMessage("not-allowed"), /microphone permission/i);
  assert.match(getVoiceErrorMessage("network"), /internet|connection/i);
  assert.match(getVoiceErrorMessage("unknown-code"), /browser error/i);
});
