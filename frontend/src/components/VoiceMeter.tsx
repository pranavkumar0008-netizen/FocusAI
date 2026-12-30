import { Mic, MicOff } from "lucide-react";
import { useEffect, useState } from "react";
import type { Live } from "../bindings/Live";
import type { State } from "../bindings/State";
import { api } from "../lib/api.ts";

const HEARD: Record<State, string> = { focused: "Last heard: work talk", neutral: "Last heard: not clear", distracted: "Last heard: chit-chat" };
const BARS = 9;

/** Shows that the microphone is on, and what the last conversation counted as. */
export function VoiceMeter({ live }: { live: Live }) {
  const [levels, setLevels] = useState<number[]>([]);
  const { microphone } = live;
  useEffect(() => {
    if (!microphone) return;
    const timer = setInterval(async () => {
      if (document.hidden) return;
      const { level } = await api.voiceLevel().catch(() => ({ level: 0 }));
      setLevels((before) => [level, ...before.slice(0, BARS - 1)]);
    }, 120);
    return () => clearInterval(timer);
  }, [microphone]);
  if (!live.session || live.session.mode === "apps") return null;
  return (
    <p className={`voice-meter ${microphone ? "on" : ""}`} role="status">
      {microphone ? <Mic size={16} aria-hidden="true" /> : <MicOff size={16} aria-hidden="true" />}
      {microphone && <span className="bars" aria-hidden="true">{Array.from({ length: BARS }, (_, index) => <i key={index} style={{ transform: `scaleY(${0.12 + (levels[index] ?? 0) * 0.88})` }} />)}</span>}
      <span>{!microphone ? "Microphone not available. Trying again." : live.last_talk ? HEARD[live.last_talk] : "Microphone on"}</span>
    </p>
  );
}
