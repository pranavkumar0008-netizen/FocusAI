import { useState } from "react";
import { ArrowRight, Coffee, Smartphone, Sparkles } from "lucide-react";
import { getDailyStatsDisplay } from "../focusStatus";
import { CATEGORY_OPTIONS, formatDuration, friendlyApp, greeting } from "../lib/format";
import { postJson } from "../lib/api";
import { AppBars, BalanceBar, WeekChart } from "../components/charts";
import { Hero } from "../components/Hero";
import { Card, Choice, Empty, Message } from "../components/ui";

function daySentence(daily, longest) {
  if (!daily.available) return "Nothing recorded yet. Pick a length and make a start.";
  if (daily.focusSeconds < 60) return "No focus time yet today. One short session is a good way in.";
  const stretch = longest >= 60 ? ` Your best stretch was ${formatDuration(longest)}.` : "";
  return `You have focused for ${formatDuration(daily.focusSeconds)} so far.${stretch}`;
}

function NowBadge({ assessment, activity, onSaved }) {
  // Hold on to the activity being corrected while the choices are open.
  const [target, setTarget] = useState(null);
  const [message, setMessage] = useState(null);
  const current = assessment.isFresh ? activity : null;
  const save = async (state) => {
    try {
      await postJson("/api/categories", { ...target, state });
      setMessage({ text: "Saved. Past activity is updated too." });
      setTarget(null);
      onSaved();
    } catch (error) {
      setMessage({ text: error.message, error: true });
    }
  };
  return (
    <div className="now-badge">
      <p>
        <i className={assessment.status} aria-hidden="true" />
        <span>{assessment.label}{current && ` in ${friendlyApp(current.process)}`}</span>
        {current?.category_target && !target && (
          <button type="button" className="link" onClick={() => { setTarget(current.category_target); setMessage(null); }}>Not right?</button>
        )}
      </p>
      {target && (
        <div className="correction">
          <span>Always count <b>{target.pattern}</b> as</span>
          <Choice label="Correct category" options={CATEGORY_OPTIONS} value={null} onChange={save} />
          <button type="button" className="link" onClick={() => setTarget(null)}>Cancel</button>
        </div>
      )}
      <Message error={message?.error}>{message?.text}</Message>
    </div>
  );
}

export function Today({ data, assessment, session, privacy, goTo, now, scene, openFocus }) {
  const { activity, stats, trends, intervention, phone } = data;
  const daily = getDailyStatsDisplay(stats.data, !stats.error);
  const today = trends.data?.today;
  const phoneToday = phone.data?.today;
  const suggestion = !session.active && intervention.data?.should_intervene ? intervention.data : null;
  const [suggestionError, setSuggestionError] = useState("");
  const neutral = (today?.segments || []).filter((item) => item.state === "neutral")
    .reduce((sum, item) => sum + (item.end_minute - item.start_minute) * 60, 0);
  const days = trends.data?.days || [];

  const accept = async () => {
    const ids = { intervention_id: suggestion.intervention_id, intervention_type: suggestion.type };
    const started = suggestion.type === "deep_focus"
      ? await session.startFocus(privacy.settings?.default_focus_duration_minutes || 25, ids)
      : await session.startBreak(ids);
    if (started) {
      intervention.refresh();
      openFocus();
    }
  };
  const dismiss = async () => {
    try {
      await postJson("/api/intervention/dismiss", { intervention_id: suggestion.intervention_id });
      setSuggestionError("");
      intervention.refresh();
    } catch (error) {
      setSuggestionError(error.message);
    }
  };

  return (
    <>
      <Hero
        scene={scene} session={session} privacy={privacy} now={now} onOpen={openFocus}
        title={greeting(new Date(now).getHours())}
        line={daySentence(daily, today?.longest_focus_seconds || 0)}
        badge={<NowBadge assessment={assessment} activity={activity.data} onSaved={data.refreshHistory} />}
        pc={today?.segments} phone={phoneToday?.segments}
        center={(
          <>
            <span>Focus today</span>
            <strong>{daily.available ? formatDuration(daily.focusSeconds) : "0m"}</strong>
            {daily.focusSharePercent != null && <span>{daily.focusSharePercent}% focus share</span>}
          </>
        )}
      />

      {assessment.status === "paused" && (
        <div className="banner">
          <p><strong>Monitoring is paused.</strong> Turn it on to fill in your day. Everything stays on your own devices.</p>
          <button type="button" className="button primary" disabled={privacy.saving} onClick={() => privacy.setMonitoring(true)}>Turn on</button>
          <Message error>{privacy.error}</Message>
        </div>
      )}
      {suggestion && (
        <div className="banner">
          {suggestion.type === "deep_focus" ? <Sparkles size={20} /> : <Coffee size={20} />}
          <p><strong>{suggestion.message}</strong><br /><span className="muted small">{suggestion.reason}</span></p>
          <div className="row">
            <button type="button" className="button primary" disabled={session.busy} onClick={accept}>
              {suggestion.type === "deep_focus" ? "Start focus" : "Take a break"}
            </button>
            <button type="button" className="button" onClick={dismiss}>Not now</button>
          </div>
          <Message error>{suggestionError}</Message>
        </div>
      )}

      <div className="bento">
        <Card title="Where today went" className="wide">
          {daily.available ? (
            <>
              <BalanceBar focused={daily.focusSeconds} neutral={neutral} distracted={daily.distractionSeconds} />
              {today?.apps.length > 0 && (
                <AppBars apps={today.apps.slice(0, 5).map((app) => ({ ...app, key: `${app.process}-${app.state}`, label: friendlyApp(app.process) }))} />
              )}
            </>
          ) : <Empty title="A blank page">Your apps will appear here as you work.</Empty>}
        </Card>

        <Card title="Phone" className="phone-card">
          {phoneToday?.available ? (
            <>
              <p className="figure">{formatDuration(phoneToday.total_seconds)}</p>
              <p className="muted">
                {phoneToday.during_focus.opens > 0
                  ? `${formatDuration(phoneToday.during_focus.seconds)} of it during focus sessions, across ${phoneToday.during_focus.opens} app ${phoneToday.during_focus.opens === 1 ? "open" : "opens"}.`
                  : "None of it during focus sessions."}
              </p>
              <ul className="mini-list">
                {phoneToday.top_apps.slice(0, 4).map((app) => (
                  <li key={app.package}><i className={app.state} aria-hidden="true" /><span>{app.label}</span><b>{formatDuration(app.seconds)}</b></li>
                ))}
              </ul>
            </>
          ) : (
            <div className="phone-empty">
              <Smartphone size={30} strokeWidth={1.5} aria-hidden="true" />
              <p>{phone.data?.devices?.length ? "No phone activity synced yet today." : "Add your phone to see its time on the inner ring."}</p>
              <button type="button" className="button" onClick={() => goTo("phone")}>
                {phone.data?.devices?.length ? "Phone settings" : "Connect phone"}
              </button>
            </div>
          )}
        </Card>

        <Card
          title="This week" className="full"
          action={<button type="button" className="link" onClick={() => goTo("insights")}>All insights <ArrowRight size={14} /></button>}
        >
          {days.some((day) => day.focused + day.neutral + day.distracted > 0)
            ? <WeekChart days={days} />
            : <Empty title="The week starts here">Each day adds a column.</Empty>}
        </Card>
      </div>
    </>
  );
}
