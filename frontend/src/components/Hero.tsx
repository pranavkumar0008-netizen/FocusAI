import { motion } from "motion/react";
import type { ReactNode } from "react";
import type { Timer } from "../hooks/useLive.ts";
import { rise } from "../lib/motion.ts";
import { SessionControls } from "./SessionControls.tsx";

export function Hero({ title, line, badge, timer, minutes, onMinutes, onOpen, children }: {
  title: string; line: string; badge?: ReactNode; timer: Timer; minutes: number; onMinutes: (minutes: number) => void;
  onOpen: () => void; children: ReactNode;
}) {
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
      {children}
    </motion.section>
  );
}
