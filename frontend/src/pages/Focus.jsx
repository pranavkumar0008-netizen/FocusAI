import {
  formatDeepFocusMetric, getPersistedDeepFocusMetrics, getPersistedMeasurementUnavailableMessage,
} from "../focusStatus";
import { formatDateTime, formatDuration } from "../lib/format";
import { Hero } from "../components/Hero";
import { Card, Empty, Stat } from "../components/ui";

export function Focus({ session, privacy, data, now, scene, openFocus }) {
  const { summary, recent, active, metrics } = session;
  const finished = (summary?.completed_count || 0) + (summary?.ended_early_count || 0);
  const longest = Math.max(1, ...recent.map((item) => item.actual_duration_seconds || 0));
  return (
    <>
      <Hero
        scene={scene} session={session} privacy={privacy} now={now} onOpen={openFocus}
        title={active ? "You're in it" : "Make some time"}
        line={active ? "Open full screen for a quiet view. Your phone shows the same timer." : "Choose a length. The sun rises as you go."}
        pc={data.trends.data?.today?.segments} phone={data.phone.data?.today?.segments}
        center={(
          <>
            <span>Completed</span>
            <strong>{summary?.completed_count ?? 0}</strong>
            <span>{summary?.completed_count === 1 ? "session" : "sessions"}</span>
          </>
        )}
      />
      {active?.session_type === "focus" && metrics && (
        <Card title="This session">
          <div className="stats">
            <Stat label="Distractions" value={formatDeepFocusMetric(metrics, "distraction_count")} />
            <Stat label="App switches" value={formatDeepFocusMetric(metrics, "switch_count")} />
          </div>
        </Card>
      )}
      <Card title="Session log">
        <div className="stats">
          <Stat label="Finished" value={finished ? `${Math.round((summary.completed_count / finished) * 100)}%` : "--"} note={finished ? `${summary.completed_count} of ${finished}` : undefined} />
          <Stat label="Total time" value={formatDuration(summary?.total_completed_focus_seconds)} />
          <Stat label="Average" value={formatDuration(summary?.average_completed_focus_seconds)} />
        </div>
        {recent.length ? (
          <ul className="session-log">
            {recent.map((item) => {
              const measured = getPersistedDeepFocusMetrics(item);
              const done = item.status === "completed";
              return (
                <li key={item.id}>
                  <span className="orb-slot" aria-hidden="true">
                    <i className={done ? "done" : ""} style={{ "--size": `${12 + 28 * Math.sqrt((item.actual_duration_seconds || 0) / longest)}px` }} />
                  </span>
                  <div>
                    <strong>{formatDuration(item.actual_duration_seconds)}</strong>
                    <span className="muted small">{formatDateTime(item.started_at)} · {done ? "Completed" : "Ended early"}</span>
                  </div>
                  <span className="muted small">
                    {measured ? `Distractions: ${formatDeepFocusMetric(measured, "distraction_count")}` : getPersistedMeasurementUnavailableMessage(item)}
                  </span>
                </li>
              );
            })}
          </ul>
        ) : <Empty title="No sessions yet">Every session you finish leaves a sun here.</Empty>}
      </Card>
    </>
  );
}
