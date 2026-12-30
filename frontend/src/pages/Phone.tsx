import { Smartphone } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import type { Day } from "../bindings/Day";
import type { Device } from "../bindings/Device";
import type { PhoneStatus } from "../bindings/PhoneStatus";
import { AppBars } from "../components/charts.tsx";
import { Counting } from "../components/Numbers.tsx";
import { Button, Card, Empty, Message, PageHead, Stat, Switch } from "../components/ui.tsx";
import { useConfirm } from "../hooks/useConfirm.tsx";
import { type Data, useAction, useNow } from "../hooks/useData.ts";
import { api } from "../lib/api.ts";
import { formatCountdown, formatDateTime, formatDuration, plural } from "../lib/format.ts";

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
      <PageHead title="Phone">See PC and phone time together. Data goes straight between your devices over Wi-Fi, encrypted, with no cloud.</PageHead>
      <Card
        title="Phone connection" hint={status?.enabled ? "On. Your phone syncs when both are on the same Wi-Fi." : "Off"}
        action={<Switch label="Phone connection" checked={Boolean(status?.enabled)} disabled={busy || !status} onChange={toggle} />}
      >
        <Message error>{error || phone.error}</Message>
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
                <div><strong>{device.name}</strong><span className="muted small">Last synced: {formatDateTime(device.last_seen_at)}</span></div>
                <Button disabled={busy} onClick={() => remove(device)}>Disconnect</Button>
              </motion.li>
            ))}
          </ul>
        )}
      </Card>
      <Card title="Phone today" hint="Distracting apps lower the focus score only while a focus session is running. Voice only sessions leave the phone out.">
        {today && total > 0 ? (
          <>
            <div className="stats">
              <Stat label="Total" value={<Counting value={total} />} />
              <Stat label="Distracting" value={<Counting value={today.totals.distracted} />} />
              <Stat label="During focus sessions" value={formatDuration(today.focus_seconds)} note={plural(today.focus_opens, "app open")} />
            </div>
            <AppBars apps={today.apps} />
          </>
        ) : <Empty icon={Smartphone} title="No phone activity yet">Connect your phone and it will show up here after the first sync.</Empty>}
      </Card>
    </>
  );
}
