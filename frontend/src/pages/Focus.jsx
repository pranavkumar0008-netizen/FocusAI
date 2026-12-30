import {
  formatDeepFocusMetric, getDeepFocusObservationStatus, getPersistedDeepFocusMetrics,
  getPersistedMeasurementUnavailableMessage,
} from "../focusStatus";
import { formatDateTime, formatDuration } from "../lib/format";
import { Timer } from "../components/Timer";
import { Card, Empty, Stat } from "../components/ui";

export function Focus({ session, privacy }) {
  const { summary, recent, active, metrics } = session;
  const finished = (summary?.completed_count || 0) + (summary?.ended_early_count || 0);
  return (
    <>
      <header className="page-head"><h1>Focus sessions</h1></header>
      <Card className="center focus-stage">
        <Timer
          session={session}
          defaultMinutes={privacy.settings?.default_focus_duration_minutes || 25}
          onMinutesChange={privacy.setDefaultMinutes}
        />
        {active?.session_type === "focus" && metrics && (
          <div className="stats">
            <Stat label="Distractions" value={formatDeepFocusMetric(metrics, "distraction_count")} />
            <Stat label="App switches" value={formatDeepFocusMetric(metrics, "switch_count")} />
            <Stat label="Measured" value={`${Math.round(getDeepFocusObservationStatus(metrics).coverage * 100)}%`} note="of this session" />
          </div>
        )}
      </Card>
      <Card title="Your sessions">
        <div className="stats">
          <Stat label="Completed" value={summary?.completed_count ?? "--"} note={finished ? `of ${finished} started` : undefined} />
          <Stat label="Total time" value={formatDuration(summary?.total_completed_focus_seconds)} />
          <Stat label="Average" value={formatDuration(summary?.average_completed_focus_seconds)} />
        </div>
        {recent.length ? (
          <ul className="list">
            {recent.map((item) => {
              const measured = getPersistedDeepFocusMetrics(item);
              return (
                <li key={item.id}>
                  <div>
                    <strong>{formatDuration(item.actual_duration_seconds)}</strong>
                    <span className="muted small">
                      {formatDateTime(item.started_at)} · {item.status === "completed" ? "Completed" : "Ended early"}
                    </span>
                  </div>
                  <span className="muted small">
                    {measured
                      ? `Distractions: ${formatDeepFocusMetric(measured, "distraction_count")}`
                      : getPersistedMeasurementUnavailableMessage(item)}
                  </span>
                </li>
              );
            })}
          </ul>
        ) : (
          <Empty title="No sessions yet">Pick a length above and start your first one.</Empty>
        )}
      </Card>
    </>
  );
}
