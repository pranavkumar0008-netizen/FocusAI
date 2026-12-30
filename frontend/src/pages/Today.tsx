import { ArrowRight, Coffee, Smartphone, Sparkles } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import type { Day } from "../bindings/Day";
import type { Insights } from "../bindings/Insights";
import type { Live } from "../bindings/Live";
import type { State } from "../bindings/State";
import type { Target } from "../bindings/Target";
import { api } from "../lib/api.ts";
import { AppBars, BalanceBar, WeekChart } from "../components/charts.tsx";
import { Hero } from "../components/Hero.tsx";
import { Counting } from "../components/Numbers.tsx";
import { Button, Card, Choice, Empty, Message } from "../components/ui.tsx";
import { type Data, useAction } from "../hooks/useData.ts";
import type { Timer } from "../hooks/useLive.ts";
import type { Preferred } from "../hooks/usePreferences.ts";
import { formatDuration, friendlyApp, greeting, plural, STATE_OPTIONS } from "../lib/format.ts";

export interface Shared {
  timer: Timer;
  day: Data<Day>;
  insights: Data<Insights>;
  preferences: Preferred;
  openFocus: () => void;
  goTo: (page: string) => void;
  refreshHistory: () => void;
}

const NOW_LABELS: Record<State, string> = { focused: "Focused", neutral: "Neutral", distracted: "Distracted" };

function daySentence(day: Day | null) {
  if (!day) return "Looking at your day.";
  const { totals, longest_focus: longest } = day.pc;
  if (totals.focused + totals.neutral + totals.distracted === 0) return "Nothing recorded yet. Pick a length and make a start.";
  if (totals.focused < 60) return "No focus time yet today. One short session is a good way in.";
  const stretch = longest >= 60 ? ` Your best stretch was ${formatDuration(longest)}.` : "";
  return `You have focused for ${formatDuration(totals.focused)} so far.${stretch}`;
}

function nowText(live: Live | null) {
  if (!live) return "Connecting";
  if (live.status === "active" && live.state && live.app) return `${NOW_LABELS[live.state]} in ${friendlyApp(live.app)}`;
  return { paused: "Monitoring is paused", starting: "Starting", away: "Away from the PC", active: "Starting" }[live.status];
}

function NowBadge({ live, onSaved }: { live: Live | null; onSaved: () => void }) {
  // Hold on to the activity being corrected while the choices are open.
  const [target, setTarget] = useState<Target | null>(null);
  const [saved, setSaved] = useState(false);
  const { error, run } = useAction();
  const save = (state: State) => run(async () => {
    if (!target) return;
    await api.saveRule(target, state);
    setTarget(null);
    setSaved(true);
    onSaved();
  });
  return (
    <div className="now-badge">
      <p className="now">
        <i className={live?.state ?? ""} aria-hidden="true" />
        <AnimatePresence mode="popLayout" initial={false}>
          <motion.span key={nowText(live)} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} transition={{ duration: 0.2 }}>
            {nowText(live)}
          </motion.span>
        </AnimatePresence>
        {live?.target && !target && (
          <button type="button" className="link" onClick={() => { setTarget(live.target); setSaved(false); }}>Not right?</button>
        )}
      </p>
      <AnimatePresence>
        {target && (
          <motion.div className="correction" initial={{ opacity: 0, y: -8, scale: 0.96 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, scale: 0.96 }}>
            <span>Always count <b>{target.pattern}</b> as</span>
            <Choice label="Correct category" options={STATE_OPTIONS} value={null} onChange={save} />
            <button type="button" className="link" onClick={() => setTarget(null)}>Cancel</button>
          </motion.div>
        )}
      </AnimatePresence>
      <Message error={Boolean(error)}>{error || (saved && "Saved. Past activity is updated too.")}</Message>
    </div>
  );
}

function Suggestion({ timer, minutes, openFocus }: { timer: Timer; minutes: number; openFocus: () => void }) {
  const suggestion = timer.live?.session ? null : timer.live?.suggestion;
  const accept = async (id: number, focus: boolean) => {
    if (!(await timer.answer(id, true))) return;
    if (await (focus ? timer.startFocus(minutes) : timer.startBreak())) openFocus();
  };
  return (
    <AnimatePresence>
      {suggestion && (
        <motion.div key={suggestion.id} className="banner" initial={{ opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, x: 60 }}>
          {suggestion.advice === "focus" ? <Sparkles size={20} /> : <Coffee size={20} />}
          <p><strong>{suggestion.message}</strong><br /><span className="muted small">{suggestion.reason}</span></p>
          <div className="row">
            <Button kind="primary" disabled={timer.busy} onClick={() => accept(suggestion.id, suggestion.advice === "focus")}>
              {suggestion.advice === "focus" ? "Start focus" : "Take a break"}
            </Button>
            <Button disabled={timer.busy} onClick={() => timer.answer(suggestion.id, false)}>Not now</Button>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

function PhoneCard({ day, goTo }: { day: Day | null; goTo: (page: string) => void }) {
  const phone = day?.phone;
  const total = phone ? phone.totals.focused + phone.totals.neutral + phone.totals.distracted : 0;
  return (
    <Card title="Phone">
      {phone && total > 0 ? (
        <>
          <p className="figure"><Counting value={total} /></p>
          <p className="muted">
            {phone.focus_opens > 0
              ? `${formatDuration(phone.focus_seconds)} of it during focus sessions, across ${plural(phone.focus_opens, "app open")}.`
              : "None of it during focus sessions."}
          </p>
          <ul className="mini-list">
            {phone.apps.slice(0, 4).map((app) => (
              <li key={`${app.name}-${app.state}`}><i className={app.state} aria-hidden="true" /><span>{app.name}</span><b>{formatDuration(app.seconds)}</b></li>
            ))}
          </ul>
        </>
      ) : (
        <div className="phone-empty">
          <Smartphone size={30} strokeWidth={1.5} aria-hidden="true" />
          <p>No phone activity today. A connected phone fills the inner ring.</p>
          <Button onClick={() => goTo("phone")}>Phone settings</Button>
        </div>
      )}
    </Card>
  );
}

export function Today({ timer, day, insights, preferences, openFocus, goTo, refreshHistory }: Shared) {
  const { live } = timer;
  const totals = day.data?.pc.totals;
  const classified = totals ? totals.focused + totals.distracted : 0;
  const minutes = preferences.data?.focus_minutes ?? 25;
  const week = insights.data?.trends.week ?? [];

  return (
    <>
      <Hero
        timer={timer} minutes={minutes} onMinutes={(value) => preferences.update({ focus_minutes: value })} day={day.data} onOpen={openFocus}
        title={greeting(new Date().getHours())} line={daySentence(day.data)}
        badge={<NowBadge live={live} onSaved={refreshHistory} />}
        centre={(
          <>
            <span>Focus today</span>
            <strong><Counting value={totals?.focused ?? 0} format={(value) => (value < 60 ? "0m" : formatDuration(value))} /></strong>
            {totals && classified > 0 && <span>{Math.round((totals.focused / classified) * 100)}% focus share</span>}
          </>
        )}
      />
      <AnimatePresence>
        {preferences.data?.monitoring === false && (
          <motion.div className="banner" initial={{ opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, scale: 0.96 }}>
            <p><strong>Monitoring is paused.</strong> Turn it on to fill in your day. Everything stays on your own devices.</p>
            <Button kind="primary" disabled={preferences.busy} onClick={() => preferences.update({ monitoring: true })}>Turn on</Button>
          </motion.div>
        )}
      </AnimatePresence>
      <Suggestion timer={timer} minutes={minutes} openFocus={openFocus} />
      <Message error>{day.error || preferences.error}</Message>

      <div className="bento">
        <Card title="Where today went">
          {totals && totals.focused + totals.neutral + totals.distracted > 0 ? (
            <>
              <BalanceBar totals={totals} />
              <AppBars apps={(day.data?.pc.apps ?? []).slice(0, 5)} name={(app) => friendlyApp(app.name)} />
            </>
          ) : <Empty title="A blank page">Your apps will appear here as you work.</Empty>}
        </Card>
        <PhoneCard day={day.data} goTo={goTo} />
        <Card title="This week" className="full" action={<button type="button" className="link arrow" onClick={() => goTo("insights")}>All insights <ArrowRight size={14} /></button>}>
          {week.some(({ totals: sum }) => sum.focused + sum.neutral + sum.distracted > 0)
            ? <WeekChart days={week} />
            : <Empty title="The week starts here">Each day adds a column.</Empty>}
        </Card>
      </div>
    </>
  );
}
