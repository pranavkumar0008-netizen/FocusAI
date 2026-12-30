import { getSessionRemainingSeconds } from "../focusStatus";
import { formatClock, formatCountdown } from "../lib/format";
import { DayDial } from "./DayDial";
import { SessionControls } from "./SessionControls";
import { Sky } from "./Sky";

export function Hero({ title, line, badge, scene, session, privacy, now, pc, phone, center, onOpen }) {
  const { active } = session;
  return (
    <section className={`hero ${scene}`}>
      <Sky scene={scene} />
      <div className="hero-copy">
        {badge}
        <h1>{title}</h1>
        <p className="lede">{line}</p>
        <SessionControls
          session={session} onOpen={onOpen}
          defaultMinutes={privacy.settings?.default_focus_duration_minutes || 25}
          onMinutesChange={privacy.setDefaultMinutes}
        />
      </div>
      <DayDial pc={pc} phone={phone} now={now}>
        {active ? (
          <>
            <span>{active.session_type === "break" ? "On a break" : "Focusing"}</span>
            <strong>{formatCountdown(getSessionRemainingSeconds(active, now))}</strong>
            <span>until {formatClock(active.ends_at)}</span>
          </>
        ) : center}
      </DayDial>
    </section>
  );
}
