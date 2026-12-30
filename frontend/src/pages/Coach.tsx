import { Compass } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useCallback, useState } from "react";
import type { Period } from "../bindings/Period";
import type { Report } from "../bindings/Report";
import { Card, Choice, Empty, Message, PageHead } from "../components/ui.tsx";
import { useData } from "../hooks/useData.ts";
import { api } from "../lib/api.ts";
import { formatDuration, plural } from "../lib/format.ts";
import { VERDICTS, verdictOf } from "../lib/score.ts";

const PERIODS: { value: Period; label: string }[] = [
  { value: "today", label: "Today" },
  { value: "week", label: "Last 7 days" },
];

function basis({ recorded_seconds, talk_seconds, sessions }: Report) {
  const talk = talk_seconds >= 60 ? `, including ${formatDuration(talk_seconds)} of conversation` : ". No conversation was heard, so it covers apps only";
  return `Based on ${formatDuration(recorded_seconds)} of activity and ${plural(sessions, "focus session")}${talk}.`;
}

function Advice({ report }: { report: Report }) {
  return (
    <>
      <Card className="report">
        <p className={`verdict ${verdictOf(report.score)}`}>{VERDICTS[verdictOf(report.score)]}</p>
        <p className="report-text">{report.summary}</p>
        <p className="muted small">{basis(report)}</p>
      </Card>
      <Card title="How to be distracted less" hint="The change worth the most time comes first.">
        <ol className="tips">
          {report.tips.map(({ action, reason }, index) => (
            <motion.li key={action} initial={{ opacity: 0, x: -12 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: 0.12 + index * 0.08 }}>
              <strong>{action}</strong>
              <span className="muted">{reason}</span>
            </motion.li>
          ))}
        </ol>
      </Card>
    </>
  );
}

export function Coach() {
  const [period, setPeriod] = useState<Period>("today");
  const { data, error } = useData(useCallback(() => api.report(period), [period]), 30_000);
  return (
    <>
      <PageHead title="Coach">Reads your apps, conversations and focus sessions on this PC, then says how it is going and what to change.</PageHead>
      <Choice label="Period" options={PERIODS} value={period} onChange={setPeriod} />
      <Message error>{error}</Message>
      <AnimatePresence mode="wait">
        {data && (data.summary
          ? <Advice key={data.summary} report={data} />
          : <Card key="empty"><Empty icon={Compass} title="Not enough to go on yet">The coach needs 15 minutes of activity or conversation. Start a focus session and come back.</Empty></Card>)}
      </AnimatePresence>
    </>
  );
}
