import { useState } from "react";
import { Coffee, Sparkles } from "lucide-react";
import { getDailyStatsDisplay } from "../focusStatus";
import { CATEGORY_OPTIONS, formatDuration, friendlyApp, greeting } from "../lib/format";
import { postJson } from "../lib/api";
import { SessionTimeline } from "../components/charts";
import { Timer } from "../components/Timer";
import { Card, Choice, Empty, Message, Stat } from "../components/ui";

function Correction({ target, onSaved }) {
  const [open, setOpen] = useState(false);
  const [message, setMessage] = useState(null);
  if (!target) return null;
  const save = async (state) => {
    try {
      await postJson("/api/categories", { ...target, state });
      setMessage({ text: "Saved. Your history now uses this too." });
      setOpen(false);
      onSaved();
    } catch (error) {
      setMessage({ text: error.message, error: true });
    }
  };
  return (
    <div className="correction">
      {open ? (
        <>
          <span className="small">Always count <b>{target.pattern}</b> as</span>
          <Choice label="Correct category" options={CATEGORY_OPTIONS} value={null} onChange={save} />
        </>
      ) : (
        <button type="button" className="link" onClick={() => { setOpen(true); setMessage(null); }}>
          Is this wrong?
        </button>
      )}
      <Message error={message?.error}>{message?.text}</Message>
    </div>
  );
}

export function Today({ data, assessment, session, privacy, goTo }) {
  const { activity, stats, sessions, intervention, phone } = data;
  const daily = getDailyStatsDisplay(stats.data, !stats.error);
  const current = activity.data || {};
  const suggestion = intervention.data?.should_intervene ? intervention.data : null;
  const [suggestionError, setSuggestionError] = useState("");
  const [target, setTarget] = useState(null);
  const phoneToday = phone.data?.today;
  const minutes = privacy.settings?.default_focus_duration_minutes || 25;

  // Keep the correction pointed at the activity the user was looking at.
  const shownTarget = target || (assessment.isFresh ? current.category_target : null);

  const accept = async () => {
    const ids = { intervention_id: suggestion.intervention_id, intervention_type: suggestion.type };
    const started = suggestion.type === "deep_focus"
      ? await session.startFocus(minutes, ids)
      : await session.startBreak(ids);
    if (started) intervention.refresh();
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
      <header className="page-head">
        <h1>{greeting()}</h1>
        <p className="muted">{new Date().toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" })}</p>
      </header>

      {assessment.status === "paused" && (
        <Card className="notice">
          <div>
            <h2>Monitoring is paused</h2>
            <p className="muted">Turn it on to see how you spend your time. Everything stays on your devices, and you can pause whenever you like.</p>
          </div>
          <button type="button" className="button primary" disabled={privacy.saving} onClick={() => privacy.setMonitoring(true)}>
            Turn on monitoring
          </button>
          <Message error>{privacy.error}</Message>
        </Card>
      )}

      {suggestion && (
        <Card className="notice">
          <div>
            <h2>{suggestion.type === "deep_focus" ? <Sparkles size={17} /> : <Coffee size={17} />} {suggestion.message}</h2>
            <p className="muted small">{suggestion.reason}</p>
          </div>
          <div className="row">
            <button type="button" className="button primary" disabled={session.busy} onClick={accept}>
              {suggestion.type === "deep_focus" ? "Start focus" : "Take a break"}
            </button>
            <button type="button" className="button" onClick={dismiss}>Not now</button>
          </div>
          <Message error>{suggestionError}</Message>
        </Card>
      )}

      <div className="grid hero">
        <Card className="center"><Timer session={session} defaultMinutes={minutes} onMinutesChange={privacy.setDefaultMinutes} /></Card>
        <Card title="Right now">
          <div className={`now ${assessment.status}`}>
            <i aria-hidden="true" />
            <div>
              <strong>{assessment.label}</strong>
              <p className="muted">{assessment.isFresh ? friendlyApp(current.process) : assessment.message}</p>
            </div>
          </div>
          {assessment.isFresh && (
            <>
              <p className="small muted">{assessment.message}</p>
              <div className="meter" role="meter" aria-label="Focus score" aria-valuemin={0} aria-valuemax={100} aria-valuenow={current.focus_score ?? 0}>
                <span style={{ width: `${current.focus_score ?? 0}%` }} />
              </div>
              <p className="small muted">Focus score {current.focus_score ?? "--"} of 100</p>
            </>
          )}
          <div onFocusCapture={() => setTarget((held) => held || current.category_target)}>
            <Correction
              target={shownTarget}
              onSaved={() => { setTarget(null); data.refreshHistory(); }}
            />
          </div>
        </Card>
      </div>

      <Card title="Today">
        <div className="stats">
          <Stat label="Focus" value={daily.available ? formatDuration(daily.focusSeconds) : "--"} />
          <Stat label="Distracting" value={daily.available ? formatDuration(daily.distractionSeconds) : "--"} />
          <Stat
            label="Focus share" value={daily.focusSharePercent == null ? "--" : `${daily.focusSharePercent}%`}
            note="of focus + distracting time"
          />
          <Stat
            label="Phone" value={phoneToday?.available ? formatDuration(phoneToday.total_seconds) : "--"}
            note={phone.data?.devices?.length ? "all apps" : undefined}
          />
        </div>
        {phoneToday?.during_focus?.opens > 0 && (
          <p className="insight">
            You used your phone {phoneToday.during_focus.opens} {phoneToday.during_focus.opens === 1 ? "time" : "times"} during
            today&apos;s focus sessions, for {formatDuration(phoneToday.during_focus.seconds)}.
          </p>
        )}
        {phone.data && !phone.data.devices.length && (
          <button type="button" className="link" onClick={() => goTo("phone")}>Connect your phone to see the full picture</button>
        )}
      </Card>

      <Card title="Recent flow">
        {sessions.data?.recent_sessions?.length ? (
          <SessionTimeline sessions={sessions.data.recent_sessions} />
        ) : (
          <Empty title="Nothing recorded yet">Your focus and breaks will appear here as you work.</Empty>
        )}
      </Card>
    </>
  );
}
