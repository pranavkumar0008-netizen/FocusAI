import { AnimatePresence, motion } from "motion/react";
import type { SessionLog } from "../bindings/SessionLog";
import { Hero } from "../components/Hero.tsx";
import { DayDial } from "../components/DayDial.tsx";
import { Countdown, Counting } from "../components/Numbers.tsx";
import { Card, Empty, Message, Stat } from "../components/ui.tsx";
import { type Data, useNow } from "../hooks/useData.ts";
import { formatClock, formatDateTime, formatDuration, plural, secondsLeft } from "../lib/format.ts";
import { rise } from "../lib/motion.ts";
import { MODES, VERDICTS, verdictOf } from "../lib/score.ts";
import type { Shared } from "./Today.tsx";

export function Focus({ timer, day, preferences, openFocus, sessions }: Shared & { sessions: Data<SessionLog> }) {
  const { live } = timer;
  const totals = sessions.data?.totals;
  const recent = sessions.data?.recent ?? [];
  const finished = totals ? totals.completed + totals.ended_early : 0;
  const longest = Math.max(1, ...recent.map((item) => item.actual_seconds));
  const session = live?.session ?? null;
  const focusing = session?.kind === "focus";
  const now = useNow(session ? 1000 : 30_000);
  const left = session ? secondsLeft(session.ends_at, now) : 0;
  return (
    <>
      <Hero
        timer={timer} minutes={preferences.data?.focus_minutes ?? 25} onMinutes={(value) => preferences.update({ focus_minutes: value })}
        onOpen={openFocus}
        title={live?.session ? "You're in it" : "Make some time"}
        line={live?.session ? "Open full screen for a quiet view." : "Choose a length, and what the session is judged by."}
      >
        <DayDial pc={day.data?.pc.segments} phone={day.data?.phone.segments} progress={session ? 1 - left / session.planned_seconds : null}>
          {session ? (
            <>
              <span>{focusing ? "Focusing" : "On a break"}</span>
              <strong><Countdown seconds={left} /></strong>
              <span>until {formatClock(session.ends_at)}</span>
            </>
          ) : (
            <>
              <span>Completed</span>
              <strong><Counting value={totals?.completed ?? 0} format={(value) => String(Math.round(value))} /></strong>
              <span>{totals?.completed === 1 ? "session" : "sessions"}</span>
            </>
          )}
        </DayDial>
      </Hero>
      <Message error>{sessions.error}</Message>
      <AnimatePresence>
        {focusing && live && live.distractions !== null && (
          <motion.div key="now" initial="hidden" animate="shown" exit={{ opacity: 0 }}>
            <Card title="This session">
              <div className="stats">
                <Stat label="Focus score" value={live.score ?? "--"} note={VERDICTS[verdictOf(live.score)]} />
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
                  <span className="muted small">{formatDateTime(item.started_at)} · {item.completed ? "Completed" : "Ended early"} · {MODES.find(({ value }) => value === item.mode)?.label}</span>
                </div>
                <span className="muted small">
                  {item.distractions === null
                    ? item.mode === "voice" ? "No conversation heard" : "Not monitored"
                    : `${plural(item.distractions, "distraction")}${item.mode !== "voice" && (item.coverage ?? 1) < 0.8 ? " in the part observed" : ""}`}
                </span>
                <span className={`score-pill ${verdictOf(item.score)}`} title={VERDICTS[verdictOf(item.score)]}><b>{item.score ?? "--"}</b></span>
              </motion.li>
            ))}
          </motion.ul>
        ) : <Empty title="No sessions yet">Every session you finish leaves a sun here.</Empty>}
      </Card>
    </>
  );
}
