import { useState } from "react";
import { Coffee, Expand, Play, Square } from "lucide-react";
import { getDeepFocusSummaryMessage } from "../focusStatus";
import { Message } from "./ui";

export function SessionControls({ session, defaultMinutes, onMinutesChange, onOpen }) {
  const [picked, setPicked] = useState(null);
  const minutes = picked ?? defaultMinutes;
  const { active, busy } = session;
  const isBreak = active?.session_type === "break";
  const begin = async (start) => { if (await start()) onOpen(); };

  return (
    <div className="controls">
      {active ? (
        <div className="row">
          <button type="button" className="button sunlit" onClick={onOpen}><Expand size={17} />Full screen</button>
          <button type="button" className="button glass" disabled={busy} onClick={session.end}>
            <Square size={14} />End {isBreak ? "break" : "session"}
          </button>
        </div>
      ) : (
        <>
          <div className="lengths" role="group" aria-label="Focus length">
            {[25, 45, 60].map((value) => (
              <button
                key={value} type="button" aria-pressed={value === minutes}
                onClick={() => { setPicked(value); onMinutesChange?.(value); }}
              >
                <strong>{value}</strong>min
              </button>
            ))}
          </div>
          <div className="row">
            <button type="button" className="button sunlit" disabled={busy} onClick={() => begin(() => session.startFocus(minutes))}>
              <Play size={16} fill="currentColor" />Start focus
            </button>
            <button type="button" className="button glass" disabled={busy} onClick={() => begin(() => session.startBreak())}>
              <Coffee size={16} />Take 5
            </button>
          </div>
        </>
      )}
      <Message error>{session.error}</Message>
      {!active && session.result && <Message>{getDeepFocusSummaryMessage(session.result)}</Message>}
    </div>
  );
}
