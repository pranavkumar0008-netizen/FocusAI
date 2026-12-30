import { useState } from "react";
import { formatDuration, STATE_LABELS } from "../lib/format";

const CENTER = 200;

/** Noon sits at the top and midnight at the bottom, like the sun's path. */
function point(minute, radius) {
  const angle = (minute / 1440) * 2 * Math.PI + Math.PI / 2;
  return [CENTER + radius * Math.cos(angle), CENTER + radius * Math.sin(angle)];
}

function arc(start, end, radius) {
  const last = Math.max(end, start + 2.5);
  const [x1, y1] = point(start, radius);
  const [x2, y2] = point(Math.min(last, start + 1439), radius);
  return `M${x1} ${y1}A${radius} ${radius} 0 ${last - start > 720 ? 1 : 0} 1 ${x2} ${y2}`;
}

function clock(minute) {
  const date = new Date(2000, 0, 1, 0, Math.round(minute));
  return date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

export function DayDial({ pc = [], phone = [], now, children }) {
  const [active, setActive] = useState(null);
  const date = new Date(now);
  const minute = date.getHours() * 60 + date.getMinutes();
  const [sunX, sunY] = point(minute, 172);
  const rings = [
    { name: "PC", radius: 172, width: 20, items: pc },
    { name: "Phone", radius: 147, width: 9, items: phone },
  ];
  const total = (state) => pc.filter((item) => item.state === state)
    .reduce((sum, item) => sum + (item.end_minute - item.start_minute) * 60, 0);

  return (
    <div className="dial" onMouseLeave={() => setActive(null)}>
      <svg viewBox="0 0 400 400" role="img" aria-label={`Today on a 24-hour dial. PC: ${formatDuration(total("focused"))} focus, ${formatDuration(total("distracted"))} distracting.`}>
        <circle className="dial-face" cx={CENTER} cy={CENTER} r="192" />
        {rings.map((ring) => (
          <g key={ring.name} fill="none" strokeWidth={ring.width}>
            <circle className="dial-track" cx={CENTER} cy={CENTER} r={ring.radius} />
            {ring.items.map((item) => (
              <path
                key={`${item.start_minute}-${item.state}`}
                className={`arc ${item.state}`} d={arc(item.start_minute, item.end_minute, ring.radius)}
                onMouseEnter={() => setActive({ ...item, device: ring.name })}
              />
            ))}
          </g>
        ))}
        {Array.from({ length: 24 }, (_, hour) => {
          const [x1, y1] = point(hour * 60, 134);
          const [x2, y2] = point(hour * 60, hour % 6 ? 131 : 127);
          return <line key={hour} className="tick" x1={x1} y1={y1} x2={x2} y2={y2} />;
        })}
        {[["12 am", 0], ["6 am", 360], ["12 pm", 720], ["6 pm", 1080]].map(([label, at]) => {
          const [x, y] = point(at, 110);
          return <text key={label} x={x} y={y + 4}>{label}</text>;
        })}
        <circle className="now-glow" cx={sunX} cy={sunY} r="17" />
        <circle className="now-dot" cx={sunX} cy={sunY} r="8" />
      </svg>
      <div className="dial-center">
        {active ? (
          <>
            <span>{active.device}</span>
            <strong className="mid">{STATE_LABELS[active.state]}</strong>
            <span>{clock(active.start_minute)} to {clock(active.end_minute)}</span>
          </>
        ) : children}
      </div>
    </div>
  );
}
