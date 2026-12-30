import { Smartphone } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import type { Day } from "../bindings/Day";
import type { Device } from "../bindings/Device";
import type { PhoneStatus } from "../bindings/PhoneStatus";
import type { State } from "../bindings/State";
import { BalanceBar, Lanes } from "../components/charts.tsx";
import { Counting } from "../components/Numbers.tsx";
import { Button, Card, Choice, Empty, Message, PageHead, Stat, StateTag, Switch } from "../components/ui.tsx";
import { useConfirm } from "../hooks/useConfirm.tsx";
import { type Data, useAction, useNow } from "../hooks/useData.ts";
import { api } from "../lib/api.ts";
import { formatClock, formatCountdown, formatDateTime, formatDuration, plural, STATE_OPTIONS } from "../lib/format.ts";
import { phoneStory, VERDICTS, verdictOf } from "../lib/score.ts";

export function Phone({ phone, day, refreshHistory }: { phone: Data<PhoneStatus>; day: Data<Day>; refreshHistory: () => void }) {
  const [code, setCode] = useState<{ image: string; expires: number; before: number } | null>(null);
  const { busy, error, run } = useAction();
  const { ask, element } = useConfirm();
  const now = useNow(code ? 1000 : 30_000);
  const status = phone.data;
  const devices = status?.devices ?? [];
  const today = day.data?.phone;
  const total = today ? today.totals.focused + today.totals.neutral + today.totals.distracted : 0;
  const left = code ? (code.expires - now) / 1000 : 0;
  const connected = code !== null && devices.length > code.before;

  const blocked = devices.find((device) => device.usage_allowed === false);
  const setCategory = (pattern: string, state: State) => run(async () => {
    await api.saveRule({ kind: "app", pattern }, state);
    refreshHistory();
  });

  const show = () => run(async () => {
    const pairing = await api.pairPhone();
    setCode({ image: pairing.image, expires: Date.now() + pairing.seconds * 1000, before: devices.length });
  });
  const toggle = (enabled: boolean) => run(async () => {
    phone.replace(await api.setPhoneSync(enabled));
    if (!enabled) setCode(null);
  });
  const remove = (device: Device) => ask({
    title: `Disconnect ${device.name}?`, text: "Its phone activity will be deleted from this PC.", action: "Disconnect",
    run: () => void run(async () => {
      phone.replace(await api.removePhone(device.id));
      refreshHistory();
    }),
  });

  return (
    <>
      {element}
      <PageHead title="Phone">See whether you were on your phone, and what for. Data goes straight between your devices over Wi-Fi, encrypted, with no cloud.</PageHead>
      {blocked && (
        <div className="banner">
          <p><strong>{blocked.name} isn't sharing any app usage.</strong> On the phone, open FocusAI and follow its steps to turn on usage access.</p>
        </div>
      )}
      <Message error>{error || phone.error}</Message>
      {devices.length > 0 && (
        <>
          <Card title="Phone today" hint="This score is for the phone alone. The PC's score counts the phone only during focus sessions.">
            {today && total > 0 ? (
              <>
                <p className="report-text">{phoneStory(today)}</p>
                <div className="stats">
                  <Stat label="Phone focus score" value={today.score ?? "–"} note={VERDICTS[verdictOf(today.score)]} />
                  <Stat label="While using this PC" value={<Counting value={today.beside_pc} />} />
                  <Stat label="During focus sessions" value={<Counting value={today.focus_seconds} />} note={plural(today.focus_opens, "app open")} />
                </div>
                <BalanceBar totals={today.totals} />
              </>
            ) : <Empty icon={Smartphone} title="Nothing from your phone yet">{blocked ? "Turn on usage access on the phone first." : "Use the phone for a moment, then open FocusAI on it to sync."}</Empty>}
          </Card>
          {today && total > 0 && (
            <>
              <Card title="PC and phone side by side">
                <Lanes lanes={[{ name: "PC", items: day.data?.pc.segments ?? [] }, { name: "Phone", items: today.segments }]} />
              </Card>
              <Card title="What your phone was used for" hint="Change what an app counts as. Your phone follows after its next sync.">
                <ul className="list phone-apps">
                  {today.apps.map((app) => (
                    <li key={app.package}>
                      <div><strong>{app.name}</strong><span className="muted small">{formatDuration(app.seconds)}</span></div>
                      <Choice label={`Category for ${app.name}`} options={STATE_OPTIONS} value={app.state} disabled={busy} onChange={(state) => setCategory(app.package, state)} />
                    </li>
                  ))}
                </ul>
              </Card>
              <Card title="When you picked it up">
                <ul className="list">
                  {today.visits.map((visit) => (
                    <li key={visit.start}>
                      <div><strong>{visit.name}</strong><span className="muted small">{formatClock(visit.start)} · {formatDuration(visit.seconds)}</span></div>
                      <StateTag state={visit.state} />
                    </li>
                  ))}
                </ul>
              </Card>
            </>
          )}
        </>
      )}
      <Card
        title="Phone connection" hint={status?.enabled ? "On. Your phone syncs when both are on the same Wi-Fi: at once while its FocusAI is open, otherwise about every 15 minutes." : "Off"}
        action={<Switch label="Phone connection" checked={Boolean(status?.enabled)} disabled={busy || !status} onChange={toggle} />}
      >
        {!status?.enabled && <p className="muted small">Windows may ask to allow FocusAI on your network. Choose private networks only.</p>}
        <AnimatePresence mode="wait" initial={false}>
          {status?.enabled && (code && !connected && left > 0 ? (
            <motion.div key="code" className="pairing" initial={{ opacity: 0, scale: 0.94 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.94 }}>
              <img src={code.image} alt="Pairing QR code" />
              <ol>
                <li>Open FocusAI on your Android phone.</li>
                <li>Tap <b>Connect to PC</b>.</li>
                <li>Scan this code.</li>
                <li className="muted">Expires in {formatCountdown(left)}. Only scan it with your own phone.</li>
              </ol>
            </motion.div>
          ) : (
            <motion.div key="button" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
              <Message>{connected && "Your phone is connected."}</Message>
              <Button kind="primary" disabled={busy} onClick={show}>Connect a phone</Button>
            </motion.div>
          ))}
        </AnimatePresence>
        {devices.length > 0 && (
          <ul className="list">
            {devices.map((device) => (
              <motion.li key={device.id} layout initial={{ opacity: 0, x: -24 }} animate={{ opacity: 1, x: 0 }}>
                <div><strong>{device.name}</strong><span className="muted small">Last synced: {formatDateTime(device.last_seen_at)}{device.usage_allowed === null && ". Install the newest FocusAI on this phone."}</span></div>
                <Button disabled={busy} onClick={() => remove(device)}>Disconnect</Button>
              </motion.li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}
