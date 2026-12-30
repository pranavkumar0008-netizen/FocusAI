import { AnimatePresence, motion } from "motion/react";
import { type CSSProperties, Fragment, type ReactNode, useState } from "react";
import type { AppTime } from "../bindings/AppTime";
import type { Split } from "../bindings/Split";
import type { WeekDay } from "../bindings/WeekDay";
import { formatDuration, STATE_LABELS, STATES } from "../lib/format.ts";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const GROW = { type: "spring", stiffness: 90, damping: 16 } as const;
const describe = ({ totals, score }: WeekDay) =>
  [...(score === null ? [] : [`Focus score ${score}`]), ...STATES.map((state) => `${STATE_LABELS[state]} ${formatDuration(totals[state])}`)].join(" · ");

export function Legend() {
  return (
    <div className="legend">
      {STATES.map((state) => <span key={state}><i className={state} aria-hidden="true" />{STATE_LABELS[state]}</span>)}
    </div>
  );
}

function Readout({ children, idle }: { children?: ReactNode; idle: string }) {
  return (
    <div className="readout small" aria-live="polite">
      <AnimatePresence mode="popLayout" initial={false}>
        <motion.p key={children ? "value" : "idle"} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.12 }}>
          {children || <span className="muted">{idle}</span>}
        </motion.p>
      </AnimatePresence>
    </div>
  );
}

const dayName = (day: WeekDay, weekday: "long" | "short") => new Date(`${day.date}T00:00`).toLocaleDateString([], { weekday });

export function WeekChart({ days }: { days: WeekDay[] }) {
  const [active, setActive] = useState<WeekDay | null>(null);
  const highest = Math.max(...days.map((day) => STATES.reduce((sum, state) => sum + day.totals[state], 0)));
  const top = Math.max(3600, Math.ceil(highest / 7200) * 7200);
  return (
    <figure className="chart">
      <Legend />
      <div className="week" onMouseLeave={() => setActive(null)}>
        <div className="week-axis" aria-hidden="true">
          <span>{formatDuration(top)}</span><span>{formatDuration(top / 2)}</span><span>0</span>
        </div>
        {days.map((day, index) => (
          <button
            key={day.date} type="button" className="week-day" aria-label={`${dayName(day, "long")}: ${describe(day)}`}
            onMouseEnter={() => setActive(day)} onFocus={() => setActive(day)} onBlur={() => setActive(null)}
          >
            <span className="week-column">
              {[...STATES].reverse().map((state) => day.totals[state] > 0 && (
                <motion.i
                  key={state} className={state} transition={{ ...GROW, delay: index * 0.05 }}
                  initial={{ height: 0 }} whileInView={{ height: `${(day.totals[state] / top) * 100}%` }} viewport={{ once: true }}
                />
              ))}
            </span>
            <span className={index === days.length - 1 ? "today" : ""}>{index === days.length - 1 ? "Today" : dayName(day, "short")}</span>
          </button>
        ))}
      </div>
      <Readout idle="Point at a day to see its times.">{active && `${dayName(active, "long")}: ${describe(active)}`}</Readout>
    </figure>
  );
}

const hourLabel = (hour: number) => `${hour % 12 || 12} ${hour < 12 ? "am" : "pm"}`;

export function FocusHeatmap({ rows }: { rows: number[][] }) {
  const [active, setActive] = useState<{ day: number; hour: number } | null>(null);
  const peak = Math.max(1, ...rows.flat());
  return (
    <figure className="chart">
      <div className="heatmap" role="img" aria-label="Focus time by weekday and hour. Stronger colour means more focus." onMouseLeave={() => setActive(null)}>
        {rows.map((row, day) => (
          <Fragment key={WEEKDAYS[day]}>
            <span className="muted small">{WEEKDAYS[day]}</span>
            {row.map((seconds, hour) => (
              <motion.i
                key={hour} className={seconds ? "filled" : ""} style={seconds ? { "--level": `${20 + Math.round((seconds / peak) * 80)}%` } as CSSProperties : undefined}
                initial={{ opacity: 0, scale: 0.4 }} whileInView={{ opacity: 1, scale: 1 }} viewport={{ once: true }}
                transition={{ duration: 0.35, delay: (day + hour) * 0.016 }} onMouseEnter={() => setActive({ day, hour })}
              />
            ))}
          </Fragment>
        ))}
        <span />
        {Array.from({ length: 24 }, (_, hour) => <b key={hour} className="muted">{hour % 6 === 0 ? hourLabel(hour) : ""}</b>)}
      </div>
      <Readout idle="Stronger colour means more focus. Point at a square for details.">
        {active && `${WEEKDAYS[active.day]}, ${hourLabel(active.hour)}: ${formatDuration(rows[active.day]?.[active.hour])} of focus`}
      </Readout>
    </figure>
  );
}

export function BalanceBar({ totals }: { totals: Split }) {
  const shown = STATES.filter((state) => totals[state] > 0);
  return (
    <div className="balance">
      <motion.div className="balance-bar" aria-hidden="true" initial={{ clipPath: "inset(0 100% 0 0 round 11px)" }} animate={{ clipPath: "inset(0 0% 0 0 round 11px)" }} transition={{ duration: 0.9, delay: 0.25, ease: [0.16, 1, 0.3, 1] }}>
        {shown.map((state) => <motion.i key={state} className={state} animate={{ flexGrow: totals[state] }} transition={GROW} />)}
      </motion.div>
      <ul>
        {shown.map((state) => (
          <li key={state}>
            <strong>{formatDuration(totals[state])}</strong>
            <span className="muted small"><i className={state} aria-hidden="true" />{STATE_LABELS[state]}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function AppBars({ apps, name = (app) => app.name }: { apps: AppTime[]; name?: (app: AppTime) => string }) {
  const peak = Math.max(1, ...apps.map((app) => app.seconds));
  return (
    <ul className="app-bars">
      {apps.map((app, index) => (
        <motion.li key={`${app.name}-${app.state}`} layout="position">
          <span className="app-name">{name(app)}<span className="muted small">{STATE_LABELS[app.state]}</span></span>
          <span className="track">
            <motion.i
              className={app.state} transition={{ ...GROW, delay: index * 0.06 }}
              initial={{ width: 0 }} whileInView={{ width: `${(app.seconds / peak) * 100}%` }} viewport={{ once: true }}
            />
          </span>
          <span className="value">{formatDuration(app.seconds)}</span>
        </motion.li>
      ))}
    </ul>
  );
}
