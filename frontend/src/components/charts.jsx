import { Fragment, useState } from "react";
import { formatDuration, STATE_LABELS } from "../lib/format";

const STATES = ["focused", "neutral", "distracted"];
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export function Legend() {
  return (
    <div className="legend">
      {STATES.map((state) => (
        <span key={state}><i className={state} aria-hidden="true" />{STATE_LABELS[state]}</span>
      ))}
    </div>
  );
}

function Readout({ children, idle }) {
  return <p className="readout small" aria-live="polite">{children || <span className="muted">{idle}</span>}</p>;
}

export function WeekChart({ days }) {
  const [active, setActive] = useState(null);
  const totals = days.map((day) => STATES.reduce((sum, state) => sum + day[state], 0));
  const top = Math.max(3600, Math.ceil(Math.max(...totals) / 7200) * 7200);
  const name = (day, format) => new Date(`${day.date}T00:00`).toLocaleDateString([], { weekday: format });
  return (
    <figure className="chart">
      <Legend />
      <div className="week" onMouseLeave={() => setActive(null)}>
        <div className="week-axis" aria-hidden="true">
          <span>{formatDuration(top)}</span><span>{formatDuration(top / 2)}</span><span>0</span>
        </div>
        {days.map((day, index) => (
          <button
            key={day.date} type="button" className="week-day"
            onMouseEnter={() => setActive(day)} onFocus={() => setActive(day)} onBlur={() => setActive(null)}
            aria-label={`${name(day, "long")}: ${STATES.map((state) => `${STATE_LABELS[state]} ${formatDuration(day[state])}`).join(", ")}`}
          >
            <span className="week-column">
              {[...STATES].reverse().map((state) => day[state] > 0 && (
                <i key={state} className={state} style={{ height: `${(day[state] / top) * 100}%` }} />
              ))}
            </span>
            <span className={index === days.length - 1 ? "today" : ""}>
              {index === days.length - 1 ? "Today" : name(day, "short")}
            </span>
          </button>
        ))}
      </div>
      <Readout idle="Point at a day to see its times.">
        {active && `${name(active, "long")}: ${STATES.map((state) => `${STATE_LABELS[state]} ${formatDuration(active[state])}`).join(" · ")}`}
      </Readout>
    </figure>
  );
}

export function FocusHeatmap({ rows }) {
  const [active, setActive] = useState(null);
  const peak = Math.max(1, ...rows.flat());
  const describe = (day, hour) =>
    `${WEEKDAYS[day]}, ${hourLabel(hour)}: ${formatDuration(rows[day][hour])} of focus`;
  return (
    <figure className="chart">
      <div className="heatmap" role="img" aria-label="Focus time by weekday and hour. Stronger colour means more focus." onMouseLeave={() => setActive(null)}>
        {rows.map((row, day) => (
          <Fragment key={WEEKDAYS[day]}>
            <span className="muted small">{WEEKDAYS[day]}</span>
            {row.map((seconds, hour) => (
              <i
                key={hour}
                style={seconds ? { "--level": `${20 + Math.round((seconds / peak) * 80)}%` } : undefined}
                className={seconds ? "filled" : ""}
                onMouseEnter={() => setActive([day, hour])}
              />
            ))}
          </Fragment>
        ))}
        <span />
        {Array.from({ length: 24 }, (_, hour) => (
          <b key={hour} className="muted">{hour % 6 === 0 ? hourLabel(hour) : ""}</b>
        ))}
      </div>
      <Readout idle="Stronger colour means more focus. Point at a cell for details.">
        {active && describe(...active)}
      </Readout>
    </figure>
  );
}

const hourLabel = (hour) => `${hour % 12 || 12} ${hour < 12 ? "am" : "pm"}`;

export function BalanceBar({ focused, neutral, distracted }) {
  const parts = { focused, neutral, distracted };
  const shown = STATES.filter((state) => parts[state] > 0);
  return (
    <div className="balance">
      <div className="balance-bar" aria-hidden="true">
        {shown.map((state) => <i key={state} className={state} style={{ flexGrow: parts[state] }} />)}
      </div>
      <ul>
        {shown.map((state) => (
          <li key={state}>
            <strong>{formatDuration(parts[state])}</strong>
            <span className="muted small"><i className={state} aria-hidden="true" />{STATE_LABELS[state]}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function AppBars({ apps }) {
  const peak = Math.max(1, ...apps.map((app) => app.seconds));
  return (
    <ul className="app-bars">
      {apps.map((app) => (
        <li key={app.key}>
          <span className="app-name">{app.label}<span className="muted small">{STATE_LABELS[app.state]}</span></span>
          <span className="track"><i className={app.state} style={{ width: `${(app.seconds / peak) * 100}%` }} /></span>
          <span className="value">{formatDuration(app.seconds)}</span>
        </li>
      ))}
    </ul>
  );
}
