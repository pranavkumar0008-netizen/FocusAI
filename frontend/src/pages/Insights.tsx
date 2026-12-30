import type { Insights as InsightsData } from "../bindings/Insights";
import { AppBars, FocusHeatmap, WeekChart } from "../components/charts.tsx";
import { Card, Empty, Message, PageHead, Stat } from "../components/ui.tsx";
import type { Data } from "../hooks/useData.ts";
import { formatDuration, friendlyApp } from "../lib/format.ts";

export function Insights({ insights }: { insights: Data<InsightsData> }) {
  const { data } = insights;
  const week = data?.trends.week ?? [];
  const heatmap = data?.trends.heatmap ?? [];
  const average = (value: number | null | undefined) => (value == null ? "--" : formatDuration(value));
  return (
    <>
      <PageHead title="Insights">What your own history says, and nothing it doesn't.</PageHead>
      <Message error>{insights.error}</Message>
      <Card title="Last 7 days">
        {week.some(({ totals }) => totals.focused + totals.neutral + totals.distracted > 0)
          ? <WeekChart days={week} />
          : <Empty title="No activity this week">Your days will build up here once monitoring is on.</Empty>}
      </Card>
      <Card title="When you focus best" hint="Focus time by hour, last 28 days">
        {heatmap.flat().some(Boolean) ? <FocusHeatmap rows={heatmap} /> : <Empty title="Not enough focus time yet">A pattern appears after a few days of use.</Empty>}
      </Card>
      <div className="grid">
        <Card title="Your patterns">
          <div className="stats">
            <Stat label="Usual focus stretch" value={average(data?.averages.focus)} />
            <Stat label="Usual distraction" value={average(data?.averages.distraction)} />
            <Stat label="Time to refocus" value={average(data?.averages.refocus)} />
          </div>
          {data && data.averages.focus === null && <p className="muted small">These fill in once there are enough examples to be reliable.</p>}
        </Card>
        <Card title="Outlook" hint="Based only on your own history">
          <p>{data?.outlook.summary ?? "Looking at your history..."}</p>
          {data?.outlook.reasons.map((reason) => <p key={reason} className="muted small">{reason}</p>)}
        </Card>
      </div>
      <Card title="Most used on this PC">
        {data?.apps.length ? <AppBars apps={data.apps} name={(app) => friendlyApp(app.name)} /> : <Empty title="No apps recorded yet">Apps you use will be listed here.</Empty>}
      </Card>
    </>
  );
}
