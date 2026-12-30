import { Mic, Square } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import type { CSSProperties } from "react";
import { Button, Card, Empty, Message, PageHead } from "../components/ui.tsx";
import { useVoice } from "../hooks/useVoice.ts";
import { formatCountdown } from "../lib/format.ts";

const HALF = 24;

/** Recent loudness, newest in the middle, like ripples from a voice. */
function Wave({ levels, active }: { levels: number[]; active: boolean }) {
  return (
    <div className={`wave ${active ? "on" : ""}`} aria-hidden="true">
      {Array.from({ length: HALF * 2 }, (_, index) => {
        const level = active ? levels[index < HALF ? HALF - 1 - index : index - HALF] ?? 0 : 0;
        return <i key={index} style={{ transform: `scaleY(${0.05 + level * 0.95})` }} />;
      })}
    </div>
  );
}

export function Voice() {
  const voice = useVoice();
  const { step, heard, levels, lines, summary } = voice;
  const listening = step === "listening";
  return (
    <>
      <PageHead title="Voice check-in">Say what you are working on. Your voice stays on this PC: FocusAI listens only between Start and Stop, and never saves audio.</PageHead>
      {voice.available === false ? (
        <Card><Empty icon={Mic} title="Voice is not available">The speech model is missing. Reinstalling FocusAI puts it back.</Empty></Card>
      ) : (
        <Card>
          <div className="voice">
            <motion.button
              type="button" className={`mic ${listening ? "on" : ""}`} disabled={!voice.available || step === "writing" || step === "checking"}
              aria-label={listening ? "Stop" : "Start"} onClick={listening ? voice.stop : voice.start}
              whileHover={{ scale: 1.05 }} whileTap={{ scale: 0.92 }} style={{ "--loud": listening ? heard?.level ?? 0 : 0 } as CSSProperties}
            >
              {listening ? <Square size={26} fill="currentColor" /> : <Mic size={32} />}
            </motion.button>
            <Wave levels={levels} active={listening} />
            <p className="muted" role="status">
              {listening ? `Listening ${formatCountdown(heard?.seconds ?? 0)}. Press the button when you finish.`
                : step === "writing" ? "Turning your speech into text..." : "Press the microphone and talk."}
            </p>
          </div>
          <Message error>{voice.error}</Message>
          {lines.length > 0 && (
            <>
              <div className="transcript" aria-live="polite">
                {lines.map((line, index) => (
                  <motion.p key={index} initial={{ opacity: 0, filter: "blur(6px)" }} animate={{ opacity: 1, filter: "blur(0px)" }} transition={{ duration: 0.5 }}>{line}</motion.p>
                ))}
              </div>
              <div className="row">
                <Button kind="primary" disabled={step !== "idle"} onClick={voice.check}>Check what I said</Button>
                <Button disabled={step !== "idle"} onClick={voice.clear}>Clear</Button>
              </div>
            </>
          )}
        </Card>
      )}
      <AnimatePresence>
        {summary && (
          <motion.div key={summary.label} initial="hidden" animate="shown" exit={{ opacity: 0 }}>
            <Card title={summary.label} hint="A guess from the words used. It doesn't change your numbers."><p>{summary.summary}</p></Card>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  );
}
