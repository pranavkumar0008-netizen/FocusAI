import { useCallback, useEffect, useRef, useState } from "react";
import { requestJson } from "../lib/api";

/** Load a path now and on an interval; older replies never replace newer ones. */
export function usePolling(path, intervalMs) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const generation = useRef(0);

  const refresh = useCallback(async () => {
    const request = ++generation.current;
    try {
      const result = await requestJson(path);
      if (request === generation.current) {
        setData(result);
        setError(null);
      }
      return result;
    } catch (failure) {
      if (request === generation.current) setError(failure);
      return null;
    }
  }, [path]);

  const replace = useCallback((value) => {
    generation.current += 1;
    setData(value);
    setError(null);
  }, []);

  useEffect(() => {
    const first = setTimeout(refresh, 0);
    const timer = setInterval(refresh, intervalMs);
    return () => {
      generation.current += 1;
      clearTimeout(first);
      clearInterval(timer);
    };
  }, [refresh, intervalMs]);

  return { data, error, refresh, replace };
}

export function useNow(intervalMs = 1000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(timer);
  }, [intervalMs]);
  return now;
}
