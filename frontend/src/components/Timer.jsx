import { useState } from "react";
import { getDeepFocusSummaryMessage, getSessionRemainingSeconds } from "../focusStatus";
import { formatCountdown } from "../lib/format";
import { useNow } from "../hooks/usePolling";
import { Choice, Message } from "./ui";

const RADIUS = 92;
const LENGTH = 2 * Math.PI * RADIUS;

export function Timer({ session, defaultMinutes = 25, onMinutesChange }) {
  const now = useNow();
  const [picked, setPicked] = useState(null);
  const minutes = picked ?? defaultMinutes;
  const { active } = session;
  const planned = active
    ? active.planned_duration_seconds ?? active.duration_seconds
    : minutes * 60;
  const remaining = active ? getSessionRemainingSeconds(active, now) : planned;
  const label = !active ? "Ready" : active.session_type === "break" ? "Break" : "Focusing";

  return (
    <div className="timer">
      <div className="ring">
        <svg viewBox="0 0 200 200" aria-hidden="true">
          <circle cx="100" cy="100" r={RADIUS} />
          <circle
            className="progress" cx="100" cy="100" r={RADIUS}
            strokeDasharray={LENGTH}
            strokeDashoffset={LENGTH * (1 - Math.min(1, remaining / Math.max(1, planned)))}
          />
        </svg>
        <div role="timer" aria-label={`${label}, ${formatCountdown(remaining)} remaining`}>
          <strong>{formatCountdown(remaining)}</strong>
          <span className="muted">{label}</span>
        </div>
      </div>

      {active ? (
        <button type="button" className="button" disabled={session.busy} onClick={session.end}>
          End {active.session_type === "break" ? "break" : "session"}
        </button>
      ) : (
        <>
          <Choice
            label="Focus length" value={minutes}
            options={[25, 45, 60].map((value) => ({ value, label: `${value} min` }))}
            onChange={(value) => { setPicked(value); onMinutesChange?.(value); }}
          />
          <div className="row center">
            <button type="button" className="button primary" disabled={session.busy} onClick={() => session.startFocus(minutes)}>
              Start focus
            </button>
            <button type="button" className="button" disabled={session.busy} onClick={() => session.startBreak()}>
              5 min break
            </button>
          </div>
        </>
      )}
      <Message error>{session.error}</Message>
      {!active && session.result && <Message>{getDeepFocusSummaryMessage(session.result)}</Message>}
    </div>
  );
}
