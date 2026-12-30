import { useState } from "react";
import { downloadDataExport, getExportFilename, parseDataExport } from "../dataExport";
import { postJson } from "../lib/api";
import { Card, Choice, Message, Switch } from "../components/ui";

export function Settings({ privacy, theme, setTheme, data, desktop, scene, setScene, sceneOptions }) {
  const [message, setMessage] = useState(null);
  const [busy, setBusy] = useState(false);
  const settings = privacy.settings;

  const run = async (action) => {
    setBusy(true);
    setMessage(null);
    try {
      setMessage({ text: await action() });
    } catch (error) {
      setMessage({ text: error.message, error: true });
    } finally {
      setBusy(false);
    }
  };
  const exportData = () => run(async () => {
    const response = await fetch("/api/privacy/export");
    if (!response.ok) throw new Error("Your data could not be exported. Try again later.");
    const text = await response.text();
    parseDataExport(text);
    downloadDataExport(text, getExportFilename(response.headers.get("content-disposition")));
    return "Your export has been downloaded.";
  });
  const deleteHistory = () => {
    if (!window.confirm("Delete all recorded PC and phone activity from this PC? Focus sessions are kept. This cannot be undone.")) return;
    run(async () => {
      const reply = await postJson("/api/privacy/activity/delete", { confirm: true });
      data.refreshHistory();
      return `Deleted ${reply.deleted_activity_records} PC activity records and all phone activity.`;
    });
  };

  return (
    <>
      <header className="page-head"><h1>Settings</h1></header>
      <Message error={message?.error || Boolean(privacy.error)}>{message?.text || privacy.error}</Message>
      <Card
        title="Monitoring" hint="Records which app is in front and counts input. It never records what you type."
        action={<Switch label="Monitoring" checked={Boolean(settings?.monitoring_enabled)} disabled={!settings || privacy.saving} onChange={privacy.setMonitoring} />}
      />
      {desktop.data?.available && (
        <Card
          title="Start with Windows" hint="Opens FocusAI quietly in the tray when you sign in."
          action={<Switch label="Start with Windows" checked={desktop.data.autostart} disabled={busy} onChange={(enabled) => run(async () => {
            desktop.replace(await postJson("/api/desktop", { autostart: enabled }));
            return "Saved.";
          })} />}
        />
      )}
      <Card title="Appearance">
        <Choice label="Theme" value={theme} onChange={setTheme} options={["system", "light", "dark"].map((value) => ({ value, label: value[0].toUpperCase() + value.slice(1) }))} />
        <div className="field">
          <p>Landscape</p>
          <Choice label="Landscape" value={scene} onChange={setScene} options={sceneOptions} />
        </div>
      </Card>
      <Card title="Keep activity for" hint="Older PC and phone activity is deleted automatically. Focus sessions are kept.">
        <Choice
          label="Keep activity for" value={settings?.activity_retention_days} disabled={!settings || privacy.saving}
          options={(settings?.retention_options_days || [30, 90, 180, 365]).map((value) => ({ value, label: `${value} days` }))}
          onChange={(days) => {
            if (days >= settings.activity_retention_days || window.confirm(`Activity older than ${days} days will be deleted now. Continue?`)) {
              privacy.update({ activity_retention_days: days });
            }
          }}
        />
      </Card>
      <Card title="Your data" hint="Stored only on this PC. Exports leave out window titles.">
        <div className="row">
          <button type="button" className="button" disabled={busy} onClick={exportData}>Export my data</button>
          <button type="button" className="button danger" disabled={busy} onClick={deleteHistory}>Delete activity history</button>
        </div>
      </Card>
    </>
  );
}
