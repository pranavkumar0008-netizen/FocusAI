import { useEffect, useRef } from "react";
import { Minimize2 } from "lucide-react";
import { getSessionRemainingSeconds } from "../focusStatus";
import { formatClock, formatCountdown } from "../lib/format";
import { Sky } from "./Sky";

/** A quiet full-window view where the sun rises as the session progresses. */
export function FocusMode({ session, now, onClose }) {
  const { active } = session;
  const dialog = useRef(null);
  useEffect(() => {
    const element = dialog.current;
    element.showModal();
    return () => element.close();
  }, []);

  const planned = active.planned_duration_seconds ?? active.duration_seconds;
  const remaining = getSessionRemainingSeconds(active, now);
  const progress = Math.min(1, Math.max(0, 1 - remaining / Math.max(1, planned)));
  const isBreak = active.session_type === "break";

  return (
    <dialog ref={dialog} className="focus-mode" aria-label={isBreak ? "Break" : "Focus session"} onCancel={(event) => { event.preventDefault(); onClose(); }}>
      <Sky scene={isBreak ? "dusk" : "dawn"} sun={isBreak ? 1 - progress : progress} />
      {!isBreak && <Sky scene="day" sun={progress} className="veil" style={{ "--veil": progress }} />}
      <button type="button" className="button glass leave" onClick={onClose}><Minimize2 size={16} />Back to FocusAI</button>
      <div className="focus-copy">
        <p>{isBreak ? "Rest your eyes. Look far away." : "One thing at a time."}</p>
        <strong role="timer" aria-label={`${formatCountdown(remaining)} remaining`}>{formatCountdown(remaining)}</strong>
        <div className="row">
          <span>Ends at {formatClock(active.ends_at)}</span>
          <button type="button" className="button glass" disabled={session.busy} onClick={session.end}>
            End {isBreak ? "break" : "session"}
          </button>
        </div>
      </div>
    </dialog>
  );
}
