import { useState } from "react";
import { Button, Card, Choice, Message, PageHead, Switch } from "../components/ui.tsx";
import { useConfirm } from "../hooks/useConfirm.tsx";
import { useAction, useData } from "../hooks/useData.ts";
import type { Preferred } from "../hooks/usePreferences.ts";
import { api } from "../lib/api.ts";
import { plural } from "../lib/format.ts";
import { type Motion, MOTIONS, type Theme, THEMES } from "../lib/look.ts";
import { type Scene, SCENES } from "../lib/sky.ts";

interface Look {
  theme: Theme; setTheme: (value: Theme) => void;
  scene: Scene; setScene: (value: Scene) => void;
  motion: Motion; setMotion: (value: Motion) => void;
}

export function Settings({ preferences, look, refreshHistory, onGuide }: { preferences: Preferred; look: Look; refreshHistory: () => void; onGuide: () => void }) {
  const [done, setDone] = useState("");
  const { busy, error, run } = useAction();
  const { ask, element } = useConfirm();
  const startup = useData(api.startup, 600_000);
  const saved = preferences.data;

  const act = (action: () => Promise<string>) => {
    setDone("");
    void run(async () => setDone(await action()));
  };
  const keepFor = (days: number) => {
    const save = () => void preferences.update({ retention_days: days }).then(refreshHistory);
    if (!saved || days >= saved.retention_days) return save();
    ask({ title: `Keep only ${days} days?`, text: "Older PC and phone activity will be deleted now. This cannot be undone.", action: "Delete older activity", run: save });
  };
  const deleteHistory = () => ask({
    title: "Delete all activity?", text: "This removes all recorded PC and phone activity, and what conversations counted as. Focus sessions are kept. This cannot be undone.", action: "Delete everything",
    run: () => act(async () => {
      const count = await api.deleteActivity();
      refreshHistory();
      return `Deleted ${plural(count, "PC activity record")} and all phone activity.`;
    }),
  });

  return (
    <>
      {element}
      <PageHead title="Settings" />
      <Card
        title="Monitoring" hint="Records which app is in front and when you last used the PC. It never sees what you type or click."
        action={<Switch label="Monitoring" checked={Boolean(saved?.monitoring)} disabled={!saved || preferences.busy} onChange={(monitoring) => preferences.update({ monitoring })} />}
      >
        <Message error>{preferences.error}</Message>
      </Card>
      <Card
        title="Start with Windows" hint="Opens FocusAI quietly in the tray when you sign in."
        action={<Switch label="Start with Windows" checked={Boolean(startup.data)} disabled={startup.data === null || busy} onChange={(enabled) => run(async () => startup.replace(await api.setStartup(enabled)))} />}
      />
      <Card title="Guided tour" hint="A one minute look at what FocusAI does." action={<Button onClick={onGuide}>Show the tour</Button>} />
      <Card title="Appearance">
        <div className="fields">
          <div className="field"><p>Theme</p><Choice label="Theme" value={look.theme} onChange={look.setTheme} options={THEMES} /></div>
          <div className="field"><p>Landscape</p><Choice label="Landscape" value={look.scene} onChange={look.setScene} options={SCENES} /></div>
          <div className="field"><p>Animations and click effects</p><Choice label="Animations and click effects" value={look.motion} onChange={look.setMotion} options={MOTIONS} /></div>
        </div>
      </Card>
      <Card title="Keep activity for" hint="Older PC and phone activity is deleted automatically. Focus sessions are kept.">
        <Choice label="Keep activity for" value={saved?.retention_days ?? null} disabled={!saved || preferences.busy} options={[30, 90, 180, 365].map((value) => ({ value, label: `${value} days` }))} onChange={keepFor} />
      </Card>
      <Card title="Your data" hint="Stored only on this PC. Exports leave out window titles.">
        <div className="row">
          <Button disabled={busy} onClick={() => act(async () => `Saved to your Downloads folder as ${await api.export()}.`)}>Export my data</Button>
          <Button kind="danger" disabled={busy} onClick={deleteHistory}>Delete activity history</Button>
        </div>
        <Message error={Boolean(error)}>{error || done}</Message>
      </Card>
    </>
  );
}
