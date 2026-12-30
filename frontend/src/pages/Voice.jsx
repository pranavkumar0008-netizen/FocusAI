import { Mic, Square } from "lucide-react";
import { Card, Empty, Message } from "../components/ui";

export function Voice({ voice }) {
  const { listening, lines, interim, analysis } = voice;
  return (
    <>
      <header className="page-head">
        <h1>Voice check-in</h1>
        <p className="muted">Say what you are working on. FocusAI listens only between Start and Stop, and never saves audio.</p>
      </header>
      {voice.supported ? (
        <Card>
          <div className="row">
            <button type="button" className={`button ${listening ? "" : "primary"}`} onClick={listening ? voice.stop : voice.start}>
              {listening ? <Square size={15} /> : <Mic size={16} />}{listening ? "Stop" : "Start"}
            </button>
            <button type="button" className="button" disabled={!lines.length || voice.analyzing} onClick={voice.analyze}>
              {voice.analyzing ? "Checking..." : "Check what I said"}
            </button>
            <button type="button" className="button" disabled={!lines.length && !interim} onClick={voice.clear}>Clear</button>
          </div>
          <Message error>{voice.error}</Message>
          <div className="transcript" aria-live="polite">
            {lines.map((line, index) => <p key={index}>{line}</p>)}
            {interim && <p className="muted">{interim}</p>}
            {!lines.length && !interim && <p className="muted">{listening ? "Listening..." : "Your words will appear here."}</p>}
          </div>
          {voice.mode && (
            <p className="muted small">
              {voice.mode === "local"
                ? "Speech is being recognised on this device."
                : "Speech is recognised by your browser's service, which may process audio online."}
            </p>
          )}
        </Card>
      ) : (
        <Card><Empty icon={Mic} title="Voice is not available here">Open FocusAI in Chrome or Edge to use voice check-ins.</Empty></Card>
      )}
      {analysis && (
        <Card title={analysis.label} hint="An estimate from the words used. It does not change your focus score.">
          <p>{analysis.summary}</p>
        </Card>
      )}
    </>
  );
}
