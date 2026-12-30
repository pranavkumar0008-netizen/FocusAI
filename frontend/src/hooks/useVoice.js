import { useEffect, useRef, useState } from "react";
import { postJson, requestJson } from "../lib/api";
import {
  DEFAULT_VOICE_LANG,
  getSpeechRecognitionInfo,
  getVoiceErrorMessage,
  resolveSpeechRecognitionConfig,
  shouldFallbackToBrowserRecognition,
} from "../voiceRecognition";

function detach(recognition) {
  recognition.onstart = null;
  recognition.onresult = null;
  recognition.onerror = null;
  recognition.onend = null;
}

const DICTATION = "/api/voice/dictation";

/** Speech recognition that runs only between an explicit start and stop. */
export function useVoice() {
  const [onDevice, setOnDevice] = useState(null);
  const [level, setLevel] = useState(0);
  const [seconds, setSeconds] = useState(0);
  const [browserSupported] = useState(() => Boolean(getSpeechRecognitionInfo()));
  const supported = Boolean(onDevice) || browserSupported;
  const [status, setStatus] = useState("idle");
  const [mode, setMode] = useState(null);
  const [lines, setLines] = useState([]);
  const [interim, setInterim] = useState("");
  const [error, setError] = useState("");
  const [analysis, setAnalysis] = useState(null);
  const [analyzing, setAnalyzing] = useState(false);
  const recognitionRef = useRef(null);
  const attempt = useRef(0);
  const stopRequested = useRef(false);
  const analysisRequest = useRef(0);

  useEffect(() => {
    let live = true;
    requestJson(DICTATION)
      .then((reply) => { if (live) setOnDevice(reply.available); })
      .catch(() => { if (live) setOnDevice(false); });
    return () => { live = false; };
  }, []);

  useEffect(() => () => {
    attempt.current += 1;
    if (recognitionRef.current) {
      detach(recognitionRef.current);
      recognitionRef.current.abort();
      recognitionRef.current = null;
    }
  }, []);

  const resetAnalysis = () => {
    analysisRequest.current += 1;
    setAnalysis(null);
    setAnalyzing(false);
  };

  const launch = (info, config) => {
    const recognition = new info.SpeechRecognition();
    const finalized = new Set();
    const isCurrent = () => recognitionRef.current === recognition;
    if (info.supportsLocalProcessing) {
      recognition.processLocally = Boolean(config.processLocally);
    }
    recognition.lang = config.lang || DEFAULT_VOICE_LANG;
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    recognitionRef.current = recognition;
    setMode(config.mode);

    const canFallBack = (code) =>
      shouldFallbackToBrowserRecognition(config, code) && !stopRequested.current;
    const fallBack = () => {
      detach(recognition);
      recognitionRef.current = null;
      try {
        recognition.abort();
      } catch {
        // The failed local attempt may already be closed.
      }
      launch(info, { mode: "browser", processLocally: false, lang: DEFAULT_VOICE_LANG });
    };

    recognition.onstart = () => { if (isCurrent()) setStatus("listening"); };
    recognition.onresult = (event) => {
      if (!isCurrent()) return;
      const pending = [];
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const text = event.results[index][0]?.transcript?.trim();
        if (!text) continue;
        if (!event.results[index].isFinal) {
          pending.push(text);
        } else if (!finalized.has(index)) {
          finalized.add(index);
          resetAnalysis();
          setLines((current) => [...current, text]);
        }
      }
      setInterim(pending.join(" "));
    };
    recognition.onerror = (event) => {
      if (!isCurrent()) return;
      if (canFallBack(event.error)) {
        fallBack();
        return;
      }
      if (event.error === "aborted" && stopRequested.current) return;
      setError(getVoiceErrorMessage(event.error));
      setStatus("error");
      setInterim("");
    };
    recognition.onend = () => {
      if (!isCurrent()) return;
      recognitionRef.current = null;
      setInterim("");
      setStatus((current) => (current === "error" ? current : "idle"));
    };

    try {
      recognition.start();
    } catch {
      if (canFallBack("service-not-allowed")) {
        fallBack();
        return;
      }
      recognitionRef.current = null;
      setStatus("error");
      setError("Speech recognition could not start.");
    }
  };

  const finishDictation = async () => {
    setStatus("transcribing");
    setLevel(0);
    try {
      const reply = await postJson(`${DICTATION}/stop`);
      resetAnalysis();
      setLines((current) => [...current, reply.text]);
      setStatus("idle");
    } catch (failure) {
      setError(failure.message);
      setStatus("error");
    }
  };

  // Checking in also tells the PC this page is still here; it stops listening otherwise.
  const dictating = onDevice && status === "listening";
  useEffect(() => {
    if (!dictating) return undefined;
    let live = true;
    const timer = setInterval(async () => {
      try {
        const reply = await requestJson(DICTATION);
        if (!live) return;
        setLevel(reply.level);
        setSeconds(reply.seconds);
        if (reply.full) {
          live = false;
          finishDictation();
        } else if (!reply.listening) {
          setStatus("idle");
        }
      } catch (failure) {
        if (!live) return;
        setError(failure.message);
        setStatus("error");
      }
    }, 200);
    return () => { live = false; clearInterval(timer); };
  // eslint-disable-next-line react-hooks/exhaustive-deps -- finishDictation only uses stable setters.
  }, [dictating]);

  const startDictation = async () => {
    if (["starting", "listening", "transcribing"].includes(status)) return;
    setError("");
    setSeconds(0);
    setMode("on-device");
    setStatus("starting");
    try {
      await postJson(`${DICTATION}/start`);
      setStatus("listening");
    } catch (failure) {
      setError(failure.message);
      setStatus("error");
    }
  };

  const startBrowser = async () => {
    const info = getSpeechRecognitionInfo();
    if (!info) {
      setStatus("unsupported");
      return;
    }
    if (recognitionRef.current || status === "starting") return;
    const current = ++attempt.current;
    stopRequested.current = false;
    setError("");
    setInterim("");
    setStatus("starting");
    const config = await resolveSpeechRecognitionConfig(info);
    if (attempt.current === current && !stopRequested.current && config) launch(info, config);
  };

  const stopBrowser = () => {
    attempt.current += 1;
    stopRequested.current = true;
    setInterim("");
    setStatus("idle");
    try {
      recognitionRef.current?.stop();
    } catch {
      recognitionRef.current = null;
    }
  };

  const clear = () => {
    resetAnalysis();
    setLines([]);
    setInterim("");
    setError("");
  };

  const analyze = async () => {
    const text = lines.join(" ").trim();
    if (!text) return;
    const request = ++analysisRequest.current;
    setAnalyzing(true);
    setError("");
    try {
      const reply = await postJson("/api/voice/analyze", { text });
      if (request === analysisRequest.current) setAnalysis(reply.analysis);
    } catch (failure) {
      if (request === analysisRequest.current) setError(failure.message);
    } finally {
      if (request === analysisRequest.current) setAnalyzing(false);
    }
  };

  return {
    supported, checking: onDevice === null, onDevice, level, seconds, status, mode, lines, interim, error, analysis, analyzing,
    listening: status === "listening" || status === "starting",
    transcribing: status === "transcribing",
    start: onDevice ? startDictation : startBrowser,
    stop: onDevice ? finishDictation : stopBrowser,
    clear, analyze,
  };
}
