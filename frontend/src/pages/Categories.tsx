import { X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { type FormEvent, useState } from "react";
import type { RuleKind } from "../bindings/RuleKind";
import type { State } from "../bindings/State";
import type { Target } from "../bindings/Target";
import { Button, Card, Choice, Empty, Message, PageHead, StateTag } from "../components/ui.tsx";
import { useAction, useData } from "../hooks/useData.ts";
import { api } from "../lib/api.ts";
import { formatClock, formatDuration, friendlyApp, STATE_OPTIONS } from "../lib/format.ts";

const KINDS: { value: RuleKind; label: string }[] = [{ value: "site", label: "Website" }, { value: "app", label: "PC app" }];

export function Categories({ refreshHistory }: { refreshHistory: () => void }) {
  const rules = useData(api.rules, 60_000);
  const recent = useData(api.recent, 10_000);
  const { error, busy, run } = useAction();
  const [kind, setKind] = useState<RuleKind>("site");
  const [name, setName] = useState("");
  const [state, setState] = useState<State>("focused");

  const save = (rule: Target, value: State | null) => run(async () => {
    rules.replace(await api.saveRule(rule, value));
    refreshHistory();
    void recent.refresh();
  });
  const add = async (event: FormEvent) => {
    event.preventDefault();
    let pattern = name.trim().toLowerCase();
    if (kind === "app" && !pattern.includes(".")) pattern += ".exe";
    if (await save({ kind, pattern }, state)) setName("");
  };

  return (
    <>
      <PageHead title="Apps and sites">Decide what counts as focus for you. Changes apply to your past activity and your phone too.</PageHead>
      <Card title="Your categories">
        <form className="rule-form" onSubmit={add}>
          <Choice label="Type" value={kind} onChange={setKind} options={KINDS} />
          <input
            aria-label="Name" required maxLength={76} value={name} onChange={(event) => setName(event.target.value)}
            placeholder={kind === "site" ? "Name in the page title, e.g. Spotify" : "Program name, e.g. spotify"}
          />
          <Choice label="Category" value={state} onChange={setState} options={STATE_OPTIONS} />
          <Button type="submit" kind="primary" disabled={busy || !name.trim()}>Add</Button>
        </form>
        <Message error>{error || rules.error}</Message>
        {rules.data?.length ? (
          <ul className="list">
            <AnimatePresence initial={false}>
              {rules.data.map((rule) => (
                <motion.li key={`${rule.kind}-${rule.pattern}`} layout initial={{ opacity: 0, x: -24 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: 40 }}>
                  <div><strong>{rule.name ?? rule.pattern}</strong><span className="muted small">{rule.name ? "Phone app" : rule.kind === "app" ? "App" : "Website"}</span></div>
                  <div className="row">
                    <StateTag state={rule.state} />
                    <button type="button" className="icon" aria-label={`Remove ${rule.pattern}`} onClick={() => save(rule, null)}><X size={16} /></button>
                  </div>
                </motion.li>
              ))}
            </AnimatePresence>
          </ul>
        ) : <Empty title="Using the built-in categories">Add anything FocusAI gets wrong for you.</Empty>}
      </Card>
      <Card title="Recent activity">
        {recent.data?.length ? (
          <ul className="list">
            {recent.data.map((item) => (
              <li key={item.start}>
                <div>
                  <strong>{item.apps.map(friendlyApp).join(", ")}</strong>
                  <span className="muted small">{formatClock(item.start)} · {formatDuration(item.seconds)}</span>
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
