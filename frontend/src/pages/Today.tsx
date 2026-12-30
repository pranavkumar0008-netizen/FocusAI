import { ArrowRight, Coffee, Compass, Smartphone, Sparkles } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import type { Day } from "../bindings/Day";
import type { Live } from "../bindings/Live";
import type { Mode } from "../bindings/Mode";
import type { State } from "../bindings/State";
import type { Target } from "../bindings/Target";
import { api } from "../lib/api.ts";
import { BalanceBar } from "../components/charts.tsx";
import { Hero } from "../components/Hero.tsx";
import { Countdown } from "../components/Numbers.tsx";
import { ScoreRing } from "../components/ScoreRing.tsx";
import { Button, Card, Choice, Empty, Message } from "../components/ui.tsx";
import { VoiceMeter } from "../components/VoiceMeter.tsx";
import { type Data, useAction, useData, useNow } from "../hooks/useData.ts";
import type { Timer } from "../hooks/useLive.ts";
import type { Preferred } from "../hooks/usePreferences.ts";
import { formatDuration, friendlyApp, plural, secondsLeft, STATE_OPTIONS } from "../lib/format.ts";
import { distractionsOf, phoneStory, reasonFor, VERDICTS, verdictOf } from "../lib/score.ts";

export interface Shared {
  timer: Timer;
  day: Data<Day>;
  preferences: Preferred;
  openFocus: () => void;
  goTo: (page: string) => void;
  refreshHistory: () => void;
}

const NOW_LABELS: Record<State, string> = { focused: "Focused", neutral: "Neutral", distracted: "Distracted" };

const waitingFor = (mode: Mode) =>
  mode === "voice" ? "The score appears once a minute of conversation has been heard." : "The score appears after the first minute.";

function Reasons({ title, items, empty }: { title: string; items: { name: string; seconds: number; state: State }[]; empty: string }) {
  return (
    <div>
      <h3>{title}</h3>
      {items.length ? (
        <ul className="mini-list">
          {items.map((item) => <li key={`${item.name}-${item.state}`}><i className={item.state} aria-hidden="true" /><span>{item.name}</span><b>{formatDuration(item.seconds)}</b></li>)}
        </ul>
      ) : <p className="muted">{empty}</p>}
    </div>
  );
}

function nowText(live: Live | null) {
  if (!live) return "Connecting";
  if (live.session?.mode === "voice") return "Judging conversation only";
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

const todaysReport = () => api.report("today");

function TopTip({ onOpen }: { onOpen: () => void }) {
  const tip = useData(todaysReport, 30_000).data?.tips[0];
  return tip && (
    <Card className="top-tip">
      <Compass size={20} aria-hidden="true" />
      <p><strong>{tip.action}</strong><br /><span className="muted small">{tip.reason}</span></p>
      <button type="button" className="link arrow" onClick={onOpen}>Full report <ArrowRight size={14} /></button>
    </Card>
  );
}

export function Today({ timer, day, preferences, openFocus, goTo, refreshHistory }: Shared) {
  const { live } = timer;
  const session = live?.session ?? null;
  const focusing = session?.kind === "focus";
  const now = useNow(session ? 1000 : 30_000);
  const pc = day.data?.pc ?? null;
  const today = pc?.score ?? null;
  const onPhone = day.data?.phone.apps.length ? day.data.phone : null;
  const minutes = preferences.data?.focus_minutes ?? 25;
  const left = session ? secondsLeft(session.ends_at, now) : 0;
  const lost = pc ? distractionsOf(pc).slice(0, 4) : [];
  const spent = pc?.apps.filter((app) => app.state !== "distracted").slice(0, 4) ?? [];
  const recorded = pc !== null && pc.totals.focused + pc.totals.neutral + pc.totals.distracted > 0;

  // While a session runs, everything here is about that session.
  const score = focusing ? live?.score ?? null : today;
  const title = focusing && score === null ? "Session running" : VERDICTS[verdictOf(score)];
  const line = focusing
    ? score === null ? waitingFor(session.mode) : `${plural(live?.distractions ?? 0, "distraction")} this session.`
    : reasonFor(pc);

  return (
    <>
      <Hero
        timer={timer} minutes={minutes} onMinutes={(value) => preferences.update({ focus_minutes: value })} onOpen={openFocus}
        title={title} line={line} badge={<><NowBadge live={live} onSaved={refreshHistory} />{live && <VoiceMeter live={live} />}</>}
      >
        <ScoreRing score={score} label={focusing ? "This session" : "Focus score today"}>
          {session ? <span className="score-timer"><Countdown seconds={left} /> {focusing ? "left" : "of break left"}</span> : <span>out of 100</span>}
          {focusing && today !== null && <span>Today {today}</span>}
        </ScoreRing>
      </Hero>
      <AnimatePresence>
        {preferences.data?.monitoring === false && (
          <motion.div className="banner" initial={{ opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, scale: 0.96 }}>
            <p><strong>Monitoring is paused.</strong> Turn it on to get a score from the apps in use. Everything stays on this PC.</p>
            <Button kind="primary" disabled={preferences.busy} onClick={() => preferences.update({ monitoring: true })}>Turn on</Button>
          </motion.div>
        )}
      </AnimatePresence>
      <Suggestion timer={timer} minutes={minutes} openFocus={openFocus} />
      <Message error>{day.error || preferences.error}</Message>

      <TopTip onOpen={() => goTo("coach")} />
      <Card title="Today's time" hint="Focus counts fully towards the score, neutral counts half, and distracting counts nothing.">
        {recorded ? (
          <>
            <BalanceBar totals={pc.totals} />
            <div className="reasons">
              <Reasons title="Distracted by" items={lost.map((item) => ({ ...item, state: "distracted" as const }))} empty="Nothing for more than a minute." />
              <Reasons
                title="Spent on" empty="No work apps yet."
                items={[...spent.map((app) => ({ ...app, name: friendlyApp(app.name) })), ...(pc.talk.focused >= 60 ? [{ name: "Work talk", seconds: pc.talk.focused, state: "focused" as const }] : [])]}
              />
            </div>
            <button type="button" className="link arrow" onClick={() => goTo("categories")}>Change what an app counts as <ArrowRight size={14} /></button>
          </>
        ) : <Empty title="A blank page">Focus and distractions will appear here as you work.</Empty>}
      </Card>
      {onPhone && (
        <Card className="top-tip">
          <Smartphone size={20} aria-hidden="true" />
          <p>{phoneStory(onPhone)}</p>
          <button type="button" className="link arrow" onClick={() => goTo("phone")}>Phone details <ArrowRight size={14} /></button>
        </Card>
      )}
    </>
  );
}
