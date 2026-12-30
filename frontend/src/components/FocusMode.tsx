import { Minimize2 } from "lucide-react";
import { motion } from "motion/react";
import { useEffect, useRef } from "react";
import type { Session } from "../bindings/Session";
import type { Timer } from "../hooks/useLive.ts";
import { formatClock, secondsLeft } from "../lib/format.ts";
import { VERDICTS, verdictOf } from "../lib/score.ts";
import { Countdown } from "./Numbers.tsx";
import { Button } from "./ui.tsx";
import { VoiceMeter } from "./VoiceMeter.tsx";

const SPRING = { type: "spring", stiffness: 70, damping: 16 } as const;

/** A quiet view with nothing but the landscape and the time left. */
export function FocusMode({ session, timer, now, onClose }: { session: Session; timer: Timer; now: number; onClose: () => void }) {
  const panel = useRef<HTMLDivElement>(null);
  const isBreak = session.kind === "break";
  const { live } = timer;
  const score = live?.score ?? null;
  const verdict = verdictOf(score);
  useEffect(() => {
    panel.current?.focus();
    const leave = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", leave);
    return () => window.removeEventListener("keydown", leave);
  }, [onClose]);

  return (
    <motion.div
      ref={panel} className="focus-mode" role="dialog" aria-modal="true" aria-label={isBreak ? "Break" : "Focus session"} tabIndex={-1}
      initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.5 }}
    >
      <motion.div className="focus-copy" initial={{ y: 60, scale: 0.94 }} animate={{ y: 0, scale: 1 }} exit={{ y: -30 }} transition={SPRING}>
        <p>{isBreak ? "Rest your eyes. Look far away." : "One thing at a time."}</p>
        <strong><Countdown seconds={secondsLeft(session.ends_at, now)} /></strong>
        {!isBreak && live && (
          <div className="row">
            <span className={`score-pill ${verdict}`} role="status">{score === null ? "Score appears after a minute" : <>Focus score <b>{score}</b> {VERDICTS[verdict]}</>}</span>
            <VoiceMeter live={live} />
          </div>
        )}
        <div className="row">
          <span>Ends at {formatClock(session.ends_at)}</span>
          <Button kind="glass" disabled={timer.busy} onClick={timer.end}>End {isBreak ? "break" : "session"}</Button>
          <Button kind="glass" onClick={onClose}><Minimize2 size={16} />Back to FocusAI</Button>
        </div>
      </motion.div>
    </motion.div>
  );
}

/** Sunlight for a finished session. */
export function Celebration() {
  return (
    <div className="celebration" aria-hidden="true">
      {Array.from({ length: 44 }, (_, index) => {
        const angle = (index / 44) * Math.PI * 2;
        const reach = 200 + ((index * 73) % 330);
        return (
          <motion.i
            key={index} style={{ width: 5 + (index % 4) * 3, height: 5 + (index % 4) * 3 }}
            initial={{ x: 0, y: 0, opacity: 1, scale: 0 }}
            animate={{ x: Math.cos(angle) * reach, y: Math.sin(angle) * reach + 140, opacity: 0, scale: [0, 1, 0.6] }}
            transition={{ duration: 1.9 + (index % 5) * 0.2, ease: [0.16, 1, 0.3, 1] }}
          />
        );
      })}
    </div>
  );
}
