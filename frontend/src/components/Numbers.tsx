import { animate, AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useRef } from "react";
import { formatCountdown, formatDuration } from "../lib/format.ts";

/** A number that counts to its new value instead of jumping. */
export function Counting({ value, format = formatDuration }: { value: number; format?: (value: number) => string }) {
  const element = useRef<HTMLSpanElement>(null);
  const shown = useRef(0);
  const still = useReducedMotion();
  useEffect(() => {
    const show = (next: number) => {
      shown.current = next;
      if (element.current) element.current.textContent = format(next);
    };
    // Small steps, such as one more second, need no show.
    if (still || Math.abs(value - shown.current) < 5) {
      show(value);
      return;
    }
    const run = animate(shown.current, value, { duration: 1.1, ease: [0.16, 1, 0.3, 1], onUpdate: show });
    return () => run.stop();
  }, [value, format, still]);
  return <span ref={element}>{format(0)}</span>;
}

/** A clock whose digits roll as they change. */
export function Countdown({ seconds }: { seconds: number }) {
  const text = formatCountdown(seconds);
  return (
    <span className="countdown" role="timer" aria-label={`${text} remaining`}>
      {[...text].map((character, index) => (
        <span key={text.length - index} className={character === ":" ? "colon" : "digit"} aria-hidden="true">
          <AnimatePresence initial={false}>
            <motion.span
              key={character}
              initial={{ y: "-55%", opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: "55%", opacity: 0 }}
              transition={{ duration: 0.38, ease: [0.16, 1, 0.3, 1] }}
            >
              {character}
            </motion.span>
          </AnimatePresence>
        </span>
      ))}
    </span>
  );
}
