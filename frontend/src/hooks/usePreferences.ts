import { listen } from "@tauri-apps/api/event";
import { useEffect } from "react";
import type { Preferences } from "../bindings/Preferences";
import { api } from "../lib/api.ts";
import { useAction, useData } from "./useData.ts";

/** Saved settings. The tray menu can change them too. */
export function usePreferences() {
  const { data, error: loadError, replace } = useData(api.preferences, 60_000);
  const { busy, error, run } = useAction();
  useEffect(() => {
    const stop = listen<Preferences>("preferences", (event) => replace(event.payload));
    return () => { void stop.then((off) => off()); };
  }, [replace]);
  return {
    data,
    busy,
    error: error || loadError,
    update: (values: Partial<Preferences>) => run(async () => {
      if (data) replace(await api.savePreferences({ ...data, ...values }));
    }),
  };
}

export type Preferred = ReturnType<typeof usePreferences>;
