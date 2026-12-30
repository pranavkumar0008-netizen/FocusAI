import { useState } from "react";
import { X } from "lucide-react";
import { usePolling } from "../hooks/usePolling";
import { postJson } from "../lib/api";
import { CATEGORY_OPTIONS, formatClock, formatDuration, friendlyApp } from "../lib/format";
import { Card, Choice, Empty, Message, StateTag } from "../components/ui";

export function Categories({ data }) {
  const rules = usePolling("/api/categories", 60000);
  const [kind, setKind] = useState("site");
  const [name, setName] = useState("");
  const [state, setState] = useState("focused");
  const [error, setError] = useState("");
  const sessions = [...(data.sessions.data?.recent_sessions || [])].reverse();

  const save = async (rule) => {
    try {
      rules.replace(await postJson("/api/categories", rule));
      setError("");
      data.refreshHistory();
      return true;
    } catch (failure) {
      setError(failure.message);
      return false;
    }
  };
  const add = async (event) => {
    event.preventDefault();
    let pattern = name.trim().toLowerCase();
    if (kind === "app" && !pattern.includes(".")) pattern += ".exe";
    if (await save({ kind, pattern, state })) setName("");
  };

  return (
    <>
      <header className="page-head">
        <h1>Apps and sites</h1>
        <p className="muted">Decide what counts as focus for you. Changes apply to your past activity and your phone too.</p>
      </header>
      <Card title="Your categories">
        <form className="rule-form" onSubmit={add}>
          <Choice label="Type" value={kind} onChange={setKind} options={[{ value: "site", label: "Website" }, { value: "app", label: "PC app" }]} />
          <input
            aria-label="Name" required maxLength={76} value={name} onChange={(event) => setName(event.target.value)}
            placeholder={kind === "site" ? "Name in the page title, e.g. Spotify" : "Program name, e.g. spotify"}
          />
          <Choice label="Category" value={state} onChange={setState} options={CATEGORY_OPTIONS} />
          <button type="submit" className="button primary" disabled={!name.trim()}>Add</button>
        </form>
        <Message error>{error || rules.error?.message}</Message>
        {rules.data?.rules.length ? (
          <ul className="list">
            {rules.data.rules.map((rule) => (
              <li key={`${rule.kind}-${rule.pattern}`}>
                <div><strong>{rule.pattern}</strong><span className="muted small">{rule.kind === "app" ? "App" : "Website"}</span></div>
                <div className="row">
                  <StateTag state={rule.state} />
                  <button type="button" className="icon" aria-label={`Remove ${rule.pattern}`} onClick={() => save({ kind: rule.kind, pattern: rule.pattern, state: null })}>
                    <X size={16} />
                  </button>
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <Empty title="Using the built-in categories">Add anything FocusAI gets wrong for you.</Empty>
        )}
      </Card>
      <Card title="Recent activity">
        {sessions.length ? (
          <ul className="list">
            {sessions.map((item) => (
              <li key={item.id}>
                <div>
                  <strong>{item.apps.map(friendlyApp).join(", ")}</strong>
                  <span className="muted small">{formatClock(item.start_time)} · {formatDuration(item.duration_seconds)}</span>
                </div>
                <StateTag state={item.state} />
              </li>
            ))}
          </ul>
        ) : <Empty title="Nothing recorded yet">Your recent apps will appear here.</Empty>}
      </Card>
    </>
  );
}
