export const DEFAULT_VOICE_LANG = "en-IN";
export const LOCAL_VOICE_LANG_CANDIDATES = ["en-IN", "en-US"];

export function getSpeechRecognitionInfo(targetWindow = typeof window === "undefined" ? null : window) {
  if (!targetWindow) {
    return null;
  }

  const SpeechRecognition =
    targetWindow.SpeechRecognition || targetWindow.webkitSpeechRecognition;

  if (typeof SpeechRecognition !== "function") {
    return null;
  }

  const supportsLocalProcessing = Boolean(
    SpeechRecognition.prototype && "processLocally" in SpeechRecognition.prototype,
  );

  return {
    SpeechRecognition,
    supportsLocalProcessing,
  };
}

export async function resolveSpeechRecognitionConfig(
  info,
  preferredLangs = LOCAL_VOICE_LANG_CANDIDATES,
) {
  const defaultLang = preferredLangs[0] || DEFAULT_VOICE_LANG;

  if (!info || typeof info.SpeechRecognition !== "function") {
    return null;
  }

  if (!info.supportsLocalProcessing) {
    return {
      mode: "browser",
      processLocally: false,
      lang: defaultLang,
    };
  }

  if (typeof info.SpeechRecognition.available === "function") {
    for (const lang of preferredLangs) {
      try {
        const availability = await info.SpeechRecognition.available({
          langs: [lang],
          processLocally: true,
        });
        if (availability === "available") {
          return {
            mode: "local",
            processLocally: true,
            lang,
          };
        }
      } catch {
        // Ignore availability check errors and continue to the next option.
      }
    }

    return {
      mode: "browser",
      processLocally: false,
      lang: defaultLang,
    };
  }

  return {
    mode: "local",
    processLocally: true,
    lang: defaultLang,
  };
}

export function shouldFallbackToBrowserRecognition(config, errorCode) {
  if (!config || config.mode !== "local") {
    return false;
  }
  return errorCode === "language-not-supported" || errorCode === "service-not-allowed";
}

export function getVoiceErrorMessage(errorCode) {
  const messages = {
    "not-allowed": "Microphone permission was denied. Allow access and try again.",
    "service-not-allowed": "Speech recognition is unavailable in this browser.",
    "language-not-supported": "The selected speech recognition language is not available in this browser.",
    "no-speech": "No speech was detected. Press Start Listening to try again.",
    "audio-capture": "The browser could not access a microphone.",
    network: "Speech recognition could not reach the browser's speech service. Check your connection and try again.",
    aborted: "Speech recognition was stopped before it finished.",
  };

  return messages[errorCode] || "Speech recognition stopped because of a browser error.";
}
