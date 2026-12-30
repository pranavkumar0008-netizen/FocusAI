import { useCallback, useEffect, useRef, useState } from "react";
import { messageOf } from "../lib/api.ts";

export interface Data<T> {
  data: T | null;
  error: string;
  refresh: () => Promise<void>;
  replace: (value: T) => void;
}

/** Load something now and on an interval. Older replies never replace newer ones. */
export function useData<T>(load: () => Promise<T>, everyMs: number): Data<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const latest = useRef(0);

  const refresh = useCallback(async () => {
    const request = ++latest.current;
    try {
      const value = await load();
      if (request !== latest.current) return;
      setData(value);
      setError("");
    } catch (failure) {
      if (request === latest.current) setError(messageOf(failure));
    }
  }, [load]);

  const replace = useCallback((value: T) => {
    latest.current += 1;
    setData(value);
    setError("");
  }, []);

  useEffect(() => {
    const first = setTimeout(refresh, 0);
    const timer = setInterval(() => { if (!document.hidden) void refresh(); }, everyMs);
    const wake = () => { if (!document.hidden) void refresh(); };
    document.addEventListener("visibilitychange", wake);
    return () => {
      latest.current += 1;
      clearTimeout(first);
      clearInterval(timer);
      document.removeEventListener("visibilitychange", wake);
    };
  }, [refresh, everyMs]);

  return { data, error, refresh, replace };
}

/** The time, updated only as often as it is needed. */
export function useNow(everyMs = 1000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const tick = () => { if (!document.hidden) setNow(Date.now()); };
    const first = setTimeout(tick, 0);
    const timer = setInterval(tick, everyMs);
    document.addEventListener("visibilitychange", tick);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [everyMs]);
  return now;
}

/** Remember a choice on this PC. */
export function useStored<T extends string>(key: string, options: readonly T[], fallback: T) {
  const [value, setValue] = useState<T>(() => {
    const saved = localStorage.getItem(key) as T | null;
    return saved && options.includes(saved) ? saved : fallback;
  });
  const save = useCallback((next: T) => {
    localStorage.setItem(key, next);
    setValue(next);
  }, [key]);
  return [value, save] as const;
}

/** Run one action at a time and keep its error for display. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const running = useRef(false);
  const run = useCallback(async (action: () => Promise<unknown>) => {
    if (running.current) return false;
    running.current = true;
    setBusy(true);
    setError("");
    try {
      await action();
      return true;
    } catch (failure) {
      setError(messageOf(failure));
      return false;
    } finally {
      running.current = false;
      setBusy(false);
    }
  }, []);
  return { busy, error, run };
}
