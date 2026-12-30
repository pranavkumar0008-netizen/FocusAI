import { useEffect, useRef, useState } from "react";
import { getSessionActionFailureMessage, isExpiredSessionEndResponse } from "../focusStatus";
import { postJson } from "../lib/api";
import { usePolling } from "./usePolling";

/** The shared focus/break timer, which a paired phone can also control. */
export function useSession() {
  const { data, refresh } = usePolling("/api/user-session", 3000);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const inFlight = useRef(false);
  const acknowledged = useRef(new Set());

  useEffect(() => {
    const finished = data?.deep_focus_result;
    const id = finished?.result_id;
    if (!id || acknowledged.current.has(id)) return;
    acknowledged.current.add(id);
    setResult(finished);
    postJson("/api/user-session/result/ack", { result_id: id })
      .catch(() => acknowledged.current.delete(id));
  }, [data]);

  const run = async (path, body) => {
    if (inFlight.current) return false;
    inFlight.current = true;
    setBusy(true);
    setError("");
    try {
      const reply = await postJson(path, body);
      setResult(reply.deep_focus_result || null);
      await refresh();
      return true;
    } catch (failure) {
      let message = failure.message;
      if (isExpiredSessionEndResponse(path, failure.status)) {
        const latest = await refresh();
        message = getSessionActionFailureMessage({
          path,
          status: failure.status,
          responseMessage: failure.message,
          refreshedSession: latest ? latest.active_session || null : undefined,
        });
      }
      setError(message || "");
      return false;
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  };

  return {
    active: data?.active_session || null,
    metrics: data?.deep_focus_metrics || null,
    recent: data?.recent_focus_sessions || [],
    summary: data?.focus_summary || null,
    result,
    clearResult: () => setResult(null),
    busy,
    error,
    startFocus: (minutes, extra = {}) =>
      run("/api/user-session/start", { duration_minutes: minutes, ...extra }),
    startBreak: (extra = {}) => run("/api/user-session/break", extra),
    end: () => run("/api/user-session/end", {}),
  };
}
