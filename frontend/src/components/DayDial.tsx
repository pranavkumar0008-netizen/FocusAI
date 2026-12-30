import { AnimatePresence, motion } from "motion/react";
import { type ReactNode, useState } from "react";
import type { Segment } from "../bindings/Segment";
import { useNow } from "../hooks/useData.ts";
import { formatClock, formatDuration, STATE_LABELS } from "../lib/format.ts";

const CENTRE = 200;
const LABELS: [string, number][] = [["12 am", 0], ["6 am", 360], ["12 pm", 720], ["6 pm", 1080]];

/** Noon sits at the top and midnight at the bottom, like the sun's path. */
function point(minute: number, radius: number) {
  const angle = (minute / 1440) * 2 * Math.PI + Math.PI / 2;
  return [CENTRE + radius * Math.cos(angle), CENTRE + radius * Math.sin(angle)] as const;
}

function arc(start: number, end: number, radius: number) {
  const last = Math.min(Math.max(end, start + 2.5), start + 1439);
  const [x1, y1] = point(start, radius);
  const [x2, y2] = point(last, radius);
  return `M${x1} ${y1}A${radius} ${radius} 0 ${last - start > 720 ? 1 : 0} 1 ${x2} ${y2}`;
}

const clock = (minute: number) => formatClock(new Date(2000, 0, 1, 0, Math.round(minute)));

export function DayDial({ pc = [], phone = [], progress = null, children }: {
  pc?: Segment[]; phone?: Segment[]; progress?: number | null; children: ReactNode;
}) {
  const [active, setActive] = useState<(Segment & { device: string }) | null>(null);
  const date = new Date(useNow(30_000));
  const [sunX, sunY] = point(date.getHours() * 60 + date.getMinutes(), 172);
  const rings = [
    { name: "PC", radius: 172, width: 20, items: pc },
    { name: "Phone", radius: 147, width: 9, items: phone },
  ];
  const total = (state: Segment["state"]) =>
    pc.filter((item) => item.state === state).reduce((sum, item) => sum + (item.end - item.start) * 60, 0);

  return (
    <motion.div
      className="dial" onMouseLeave={() => setActive(null)}
      initial={{ opacity: 0, scale: 0.86, rotate: -14 }} animate={{ opacity: 1, scale: 1, rotate: 0 }}
      transition={{ type: "spring", stiffness: 70, damping: 15, delay: 0.1 }}
    >
      <svg viewBox="0 0 400 400" role="img" aria-label={`Today on a 24-hour dial. PC: ${formatDuration(total("focused"))} focus, ${formatDuration(total("distracted"))} distracting.`}>
        <circle className="dial-face" cx={CENTRE} cy={CENTRE} r="192" />
        {rings.map((ring) => (
          <g key={ring.name} fill="none" strokeWidth={ring.width}>
            <circle className="dial-track" cx={CENTRE} cy={CENTRE} r={ring.radius} />
            {ring.items.map((item, index) => (
              <motion.path
                key={`${item.start}-${item.state}`} className={`arc ${item.state}`} d={arc(item.start, item.end, ring.radius)}
                initial={{ pathLength: 0 }} animate={{ pathLength: 1, strokeWidth: active?.start === item.start && active.device === ring.name ? ring.width + 7 : ring.width }}
                transition={{ pathLength: { duration: 0.7, delay: 0.35 + Math.min(index * 0.04, 0.8), ease: "easeOut" }, strokeWidth: { duration: 0.18 } }}
                onMouseEnter={() => setActive({ ...item, device: ring.name })}
              />
            ))}
          </g>
        ))}
        {Array.from({ length: 24 }, (_, hour) => {
          const [x1, y1] = point(hour * 60, 134);
          const [x2, y2] = point(hour * 60, hour % 6 ? 131 : 127);
          return <line key={hour} className="tick" x1={x1} y1={y1} x2={x2} y2={y2} />;
        })}
        {LABELS.map(([label, at]) => {
          const [x, y] = point(at, 110);
          return <text key={label} x={x} y={y + 4}>{label}</text>;
        })}
        {progress !== null && (
          <motion.circle
            className="dial-progress" cx={CENTRE} cy={CENTRE} r="88" transform={`rotate(-90 ${CENTRE} ${CENTRE})`}
            initial={{ pathLength: 0 }} animate={{ pathLength: Math.max(0.001, progress) }} transition={{ duration: 0.9, ease: "linear" }}
          />
        )}
      </svg>
      {/* Outside the drawing, so its glow doesn't redraw the whole dial. */}
      <i className="now-dot" style={{ left: `${sunX / 4}%`, top: `${sunY / 4}%` }} aria-hidden="true" />
      <AnimatePresence mode="wait" initial={false}>
        <motion.div
          key={active ? `${active.device}${active.start}` : "rest"} className="dial-centre"
          initial={{ opacity: 0, scale: 0.92 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.96 }} transition={{ duration: 0.12 }}
        >
          {active ? (
            <>
              <span>{active.device}</span>
              <strong className="mid">{STATE_LABELS[active.state]}</strong>
              <span>{clock(active.start)} to {clock(active.end)}</span>
            </>
          ) : children}
        </motion.div>
      </AnimatePresence>
    </motion.div>
  );
}
