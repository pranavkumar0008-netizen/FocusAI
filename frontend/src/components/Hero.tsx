import { motion } from "motion/react";
import type { ReactNode } from "react";
import type { Day } from "../bindings/Day";
import { useNow } from "../hooks/useData.ts";
import type { Timer } from "../hooks/useLive.ts";
import { formatClock, secondsLeft } from "../lib/format.ts";
import { rise } from "../lib/motion.ts";
import { DayDial } from "./DayDial.tsx";
import { Countdown } from "./Numbers.tsx";
import { SessionControls } from "./SessionControls.tsx";

export function Hero({ title, line, badge, timer, minutes, onMinutes, day, centre, onOpen }: {
  title: string; line: string; badge?: ReactNode; timer: Timer; minutes: number; onMinutes: (minutes: number) => void;
  day: Day | null; centre: ReactNode; onOpen: () => void;
}) {
  const session = timer.live?.session;
  const now = useNow(session ? 1000 : 30_000);
  const left = session ? secondsLeft(session.ends_at, now) : 0;
  return (
    <motion.section className="hero" variants={rise}>
      <div className="hero-copy">
        {badge}
        <h1 aria-label={title}>
          {title.split(" ").map((word, index) => (
            <motion.span
              key={`${word}-${index}`} className="word" aria-hidden="true"
              initial={{ opacity: 0, y: "0.5em", rotate: 4 }} animate={{ opacity: 1, y: 0, rotate: 0 }}
              transition={{ type: "spring", stiffness: 120, damping: 14, delay: 0.12 + index * 0.09 }}
            >
              {word}
            </motion.span>
          ))}
        </h1>
        <p className="lede">{line}</p>
        <SessionControls timer={timer} minutes={minutes} onMinutes={onMinutes} onOpen={onOpen} />
      </div>
      <DayDial pc={day?.pc.segments} phone={day?.phone.segments} progress={session ? 1 - left / session.planned_seconds : null}>
        {session ? (
          <>
            <span>{session.kind === "break" ? "On a break" : "Focusing"}</span>
            <strong><Countdown seconds={left} /></strong>
            <span>until {formatClock(session.ends_at)}</span>
          </>
        ) : centre}
      </DayDial>
    </motion.section>
  );
}
