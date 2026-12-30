import { AnimatePresence, motion } from "motion/react";
import type { SessionLog } from "../bindings/SessionLog";
import { Hero } from "../components/Hero.tsx";
import { Counting } from "../components/Numbers.tsx";
import { Card, Empty, Message, Stat } from "../components/ui.tsx";
import type { Data } from "../hooks/useData.ts";
import { formatDateTime, formatDuration, plural } from "../lib/format.ts";
import { rise } from "../lib/motion.ts";
import type { Shared } from "./Today.tsx";

export function Focus({ timer, day, preferences, openFocus, sessions }: Shared & { sessions: Data<SessionLog> }) {
  const { live } = timer;
  const totals = sessions.data?.totals;
  const recent = sessions.data?.recent ?? [];
  const finished = totals ? totals.completed + totals.ended_early : 0;
  const longest = Math.max(1, ...recent.map((item) => item.actual_seconds));
  const focusing = live?.session?.kind === "focus";
  return (
    <>
      <Hero
        timer={timer} minutes={preferences.data?.focus_minutes ?? 25} onMinutes={(value) => preferences.update({ focus_minutes: value })}
        day={day.data} onOpen={openFocus}
        title={live?.session ? "You're in it" : "Make some time"}
        line={live?.session ? "Open full screen for a quiet view." : "Choose a length. The sun rises as you go."}
        centre={(
          <>
            <span>Completed</span>
            <strong><Counting value={totals?.completed ?? 0} format={(value) => String(Math.round(value))} /></strong>
            <span>{totals?.completed === 1 ? "session" : "sessions"}</span>
          </>
        )}
      />
      <Message error>{sessions.error}</Message>
      <AnimatePresence>
        {focusing && live.distractions !== null && (
          <motion.div key="now" initial="hidden" animate="shown" exit={{ opacity: 0 }}>
            <Card title="This session">
              <div className="stats">
                <Stat label="Distractions" value={live.distractions} />
                <Stat label="App switches" value={live.switches} />
              </div>
            </Card>
          </motion.div>
        )}
      </AnimatePresence>
      <Card title="Session log">
        <div className="stats">
          <Stat label="Finished" value={totals && finished ? `${Math.round((totals.completed / finished) * 100)}%` : "--"} note={totals && finished ? `${totals.completed} of ${finished}` : undefined} />
          <Stat label="Total time" value={<Counting value={totals?.total_seconds ?? 0} />} />
          <Stat label="Average" value={<Counting value={totals?.average_seconds ?? 0} />} />
        </div>
        {recent.length ? (
          <motion.ul className="session-log" variants={{ shown: { transition: { staggerChildren: 0.05 } } }} initial="hidden" whileInView="shown" viewport={{ once: true }}>
            {recent.map((item) => (
              <motion.li key={item.id} variants={rise} layout>
                <span className="orb-slot" aria-hidden="true">
                  <i className={item.completed ? "done" : ""} style={{ width: 12 + 28 * Math.sqrt(item.actual_seconds / longest), height: 12 + 28 * Math.sqrt(item.actual_seconds / longest) }} />
                </span>
                <div>
                  <strong>{formatDuration(item.actual_seconds)}</strong>
                  <span className="muted small">{formatDateTime(item.started_at)} · {item.completed ? "Completed" : "Ended early"}</span>
                </div>
                <span className="muted small">
                  {item.distractions === null
                    ? "Not monitored"
                    : `${plural(item.distractions, "distraction")}${(item.coverage ?? 1) < 0.8 ? " in the part observed" : ""}`}
                </span>
              </motion.li>
            ))}
          </motion.ul>
        ) : <Empty title="No sessions yet">Every session you finish leaves a sun here.</Empty>}
      </Card>
    </>
  );
}
