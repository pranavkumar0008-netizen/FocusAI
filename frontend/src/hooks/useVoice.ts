import { useCallback, useEffect, useState } from "react";
import type { Listening } from "../bindings/Listening";
import type { VoiceSummary } from "../bindings/VoiceSummary";
import { api, messageOf } from "../lib/api.ts";

type Step = "idle" | "listening" | "writing" | "checking";

/** Records only between an explicit Start and Stop, and stops when you leave. */
export function useVoice() {
  const [available, setAvailable] = useState<boolean | null>(null);
  const [step, setStep] = useState<Step>("idle");
  const [heard, setHeard] = useState<Listening | null>(null);
  const [levels, setLevels] = useState<number[]>([]);
  const [lines, setLines] = useState<string[]>([]);
  const [summary, setSummary] = useState<VoiceSummary | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.voiceAvailable().then(setAvailable, () => setAvailable(false));
    return () => { void api.voiceCancel().catch(() => {}); };
  }, []);

  const attempt = useCallback(async (during: Step, action: () => Promise<Step>) => {
    setError("");
    setStep(during);
    try {
      setStep(await action());
    } catch (failure) {
      setError(messageOf(failure));
      setStep("idle");
    }
  }, []);

  const stop = useCallback(() => attempt("writing", async () => {
    const text = await api.voiceStop();
    setLines((before) => [...before, text]);
    return "idle";
  }), [attempt]);

  useEffect(() => {
    if (step !== "listening") return;
    const timer = setInterval(async () => {
      const state = await api.voiceLevel().catch(() => null);
      setHeard(state);
      setLevels((before) => [state?.level ?? 0, ...before.slice(0, 23)]);
      if (state && (!state.listening || state.seconds >= 120)) void stop();
    }, 90);
    return () => clearInterval(timer);
  }, [step, stop]);

  return {
    available, step, heard, levels, lines, summary, error, stop,
    start: () => attempt("idle", async () => {
      setHeard(null);
      setLevels([]);
      setSummary(null);
      await api.voiceStart();
      return "listening";
    }),
    check: () => attempt("checking", async () => {
      setSummary(await api.voiceAnalyse(lines.join(" ").slice(0, 5000)));
      return "idle";
    }),
    clear: () => {
      setLines([]);
      setSummary(null);
      setError("");
    },
  };
}
