import { usePolling } from "../hooks/usePolling";
import { formatDuration, friendlyApp } from "../lib/format";
import { AppBars, FocusHeatmap, WeekChart } from "../components/charts";
import { Card, Empty, Message, Stat } from "../components/ui";

function mainState(app) {
  const pairs = [["focused", app.focused_seconds], ["distracted", app.distracted_seconds], ["neutral", app.neutral_seconds]];
  return pairs.sort((a, b) => b[1] - a[1])[0][0];
}

export function Insights() {
  const trends = usePolling("/api/trends", 60000);
  const history = usePolling("/api/distraction-dna", 60000);
  const forecast = usePolling("/api/predictive-focus", 60000);
  const dna = history.data;
  const days = trends.data?.days || [];
  const hasWeek = days.some((day) => day.focused + day.neutral + day.distracted > 0);
  const heat = trends.data?.focus_heatmap_seconds || [];
  const apps = (dna?.application_usage?.applications || []).slice(0, 8).map((app) => ({
    key: app.process, label: friendlyApp(app.process), seconds: app.observed_seconds, state: mainState(app),
  }));
  const average = (item) => (item?.available ? formatDuration(item.average_seconds) : "--");

  return (
    <>
      <header className="page-head"><h1>Insights</h1></header>
      <Message error>{trends.error?.message || history.error?.message}</Message>
      <Card title="Last 7 days">
        {hasWeek ? <WeekChart days={days} /> : <Empty title="No activity this week">Your days will build up here once monitoring is on.</Empty>}
      </Card>
      <Card title="When you focus best" hint={`Focus time by hour, last ${trends.data?.heatmap_days || 28} days`}>
        {heat.flat().some(Boolean) ? <FocusHeatmap rows={heat} /> : <Empty title="Not enough focus time yet">A pattern appears after a few days of use.</Empty>}
      </Card>
      <div className="grid">
        <Card title="Your patterns">
          <div className="stats">
            <Stat label="Usual focus stretch" value={average(dna?.focus?.average_duration)} />
            <Stat label="Usual distraction" value={average(dna?.distraction?.average_duration)} />
            <Stat label="Time to refocus" value={average(dna?.recovery)} />
          </div>
          {dna && !dna.focus?.average_duration?.available && (
            <p className="muted small">These fill in once there are enough examples to be reliable.</p>
          )}
        </Card>
        <Card title="Outlook" hint="Based only on your own history">
          <p>{forecast.data?.summary || forecast.error?.message || "Looking at your history..."}</p>
          {forecast.data?.reasons?.map((reason) => <p key={reason} className="muted small">{reason}</p>)}
        </Card>
      </div>
      <Card title="Most used on this PC">
        {apps.length ? <AppBars apps={apps} /> : <Empty title="No apps recorded yet">Apps you use will be listed here.</Empty>}
      </Card>
    </>
  );
}
