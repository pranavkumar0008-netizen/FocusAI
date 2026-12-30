import { Coffee, Expand, Play, Square } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import type { Session } from "../bindings/Session";
import type { Timer } from "../hooks/useLive.ts";
import { formatDuration, plural } from "../lib/format.ts";
import { Button, Message } from "./ui.tsx";

const SWAP = { initial: { opacity: 0, y: 12 }, animate: { opacity: 1, y: 0 }, exit: { opacity: 0, y: -12 }, transition: { duration: 0.2 } };

function finishedText(session: Session) {
  const time = formatDuration(session.actual_seconds);
  const start = session.completed ? `Session complete: ${time} of focus.` : `Session ended after ${time}.`;
  return session.distractions === null ? start : `${start} ${session.distractions === 0 ? "No distractions." : `${plural(session.distractions, "distraction")}.`}`;
}

export function SessionControls({ timer, minutes: preferred, onMinutes, onOpen }: {
  timer: Timer; minutes: number; onMinutes: (minutes: number) => void; onOpen: () => void;
}) {
  const [picked, setPicked] = useState<number | null>(null);
  const minutes = picked ?? preferred;
  const session = timer.live?.session ?? null;
  const finished = timer.live?.finished;
  const begin = async (start: () => Promise<boolean>) => { if (await start()) onOpen(); };

  return (
    <div className="controls">
      <AnimatePresence mode="wait" initial={false}>
        {session ? (
          <motion.div key="running" className="row" {...SWAP}>
            <Button kind="primary" className="large" onClick={onOpen}><Expand size={17} />Full screen</Button>
            <Button kind="glass" className="large" disabled={timer.busy} onClick={timer.end}>
              <Square size={14} />End {session.kind === "break" ? "break" : "session"}
            </Button>
          </motion.div>
        ) : (
          <motion.div key="ready" className="controls" {...SWAP}>
            <div className="lengths" role="group" aria-label="Focus length">
              {[25, 45, 60].map((value) => (
                <motion.button
                  key={value} type="button" aria-pressed={value === minutes} whileHover={{ y: -3 }} whileTap={{ scale: 0.93 }}
                  onClick={() => { setPicked(value); onMinutes(value); }}
                >
                  {value === minutes && <motion.i layoutId="length" className="length-mark" transition={{ type: "spring", stiffness: 380, damping: 28 }} />}
                  <strong>{value}</strong>min
                </motion.button>
              ))}
            </div>
            <div className="row">
              <Button kind="primary" className="large start" disabled={timer.busy} onClick={() => begin(() => timer.startFocus(minutes))}>
                <Play size={16} fill="currentColor" />Start focus
              </Button>
              <Button kind="glass" className="large" disabled={timer.busy} onClick={() => begin(timer.startBreak)}>
                <Coffee size={16} />Take 5
              </Button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
      <Message error>{timer.error}</Message>
      <Message>{!session && finished ? finishedText(finished) : null}</Message>
    </div>
  );
}
