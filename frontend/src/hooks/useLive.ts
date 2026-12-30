import { listen } from "@tauri-apps/api/event";
import { useEffect, useState } from "react";
import type { Live } from "../bindings/Live";
import type { Mode } from "../bindings/Mode";
import { api } from "../lib/api.ts";
import { useAction } from "./useData.ts";

/** The live state, sent by Rust whenever it changes, and the timer's controls. */
export function useLive() {
  const [live, setLive] = useState<Live | null>(null);
  const { busy, error, run } = useAction();

  useEffect(() => {
    let open = true;
    let heard = false;
    const stop = listen<Live>("live", (event) => {
      heard = true;
      setLive(event.payload);
    });
    api.live().then((value) => { if (open && !heard) setLive(value); }, () => {});
    return () => {
      open = false;
      void stop.then((off) => off());
    };
  }, []);

  const act = (action: () => Promise<Live>) => run(async () => setLive(await action()));
  return {
    live,
    busy,
    error,
    startFocus: (minutes: number, mode: Mode = "apps") => act(() => api.startFocus(minutes, mode)),
    startBreak: () => act(api.startBreak),
    end: () => act(api.endSession),
    clearFinished: () => act(api.clearFinished),
    answer: (id: number, accepted: boolean) => act(() => api.answerSuggestion(id, accepted)),
  };
}

export type Timer = ReturnType<typeof useLive>;
