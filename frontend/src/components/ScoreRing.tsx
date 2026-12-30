import { motion } from "motion/react";
import type { ReactNode } from "react";
import { VERDICTS, verdictOf } from "../lib/score.ts";
import { Counting } from "./Numbers.tsx";

const whole = (value: number) => String(Math.round(value));

/** The focus score, large enough to read from across a desk. */
export function ScoreRing({ score, label, children }: { score: number | null; label: string; children?: ReactNode }) {
  const verdict = verdictOf(score);
  return (
    <motion.div
      className={`score-ring ${verdict}`} role="img" aria-label={`${label}: ${score === null ? "no score yet" : `${score} out of 100, ${VERDICTS[verdict]}`}`}
      initial={{ opacity: 0, scale: 0.86 }} animate={{ opacity: 1, scale: 1 }} transition={{ type: "spring", stiffness: 70, damping: 15, delay: 0.1 }}
    >
      <svg viewBox="0 0 400 400" aria-hidden="true">
        <circle className="dial-face" cx="200" cy="200" r="192" />
        <circle className="score-track" cx="200" cy="200" r="168" />
        {score !== null && (
          <motion.circle
            className="score-value" cx="200" cy="200" r="168" transform="rotate(-90 200 200)"
            initial={{ pathLength: 0 }} animate={{ pathLength: Math.max(0.004, score / 100) }} transition={{ duration: 1.2, ease: [0.16, 1, 0.3, 1] }}
          />
        )}
      </svg>
      <div className="score-centre">
        <span>{label}</span>
        {score === null ? <strong className="waiting">No score yet</strong> : <strong><Counting value={score} format={whole} /></strong>}
        {children}
      </div>
    </motion.div>
  );
}
