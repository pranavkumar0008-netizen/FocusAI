import { useState } from "react";
import { Smartphone } from "lucide-react";
import { useNow } from "../hooks/usePolling";
import { postJson } from "../lib/api";
import { formatCountdown, formatDateTime, formatDuration } from "../lib/format";
import { AppBars } from "../components/charts";
import { Card, Empty, Message, Stat, Switch } from "../components/ui";

export function Phone({ phone }) {
  const [pairing, setPairing] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const now = useNow();
  const status = phone.data;
  const today = status?.today;
  const left = pairing ? (pairing.expiresAt - now) / 1000 : 0;
  const paired = pairing && status && status.devices.length > pairing.deviceCount;

  const run = async (action) => {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  };
  const showCode = async (deviceCount) => {
    const reply = await postJson("/api/devices/pairing");
    setPairing({ image: reply.qr_svg, expiresAt: Date.now() + reply.expires_in_seconds * 1000, deviceCount });
  };
  const toggle = (enabled) => run(async () => {
    phone.replace(await postJson("/api/devices/sync", { enabled }));
    if (!enabled) setPairing(null);
  });
  const remove = (device) => {
    if (!window.confirm(`Disconnect ${device.name}? Its phone activity will be deleted from this PC.`)) return;
    run(async () => phone.replace(await postJson("/api/devices/remove", { id: device.id })));
  };

  return (
    <>
      <header className="page-head">
        <h1>Phone</h1>
        <p className="muted">See PC and phone time together. Data goes straight between your devices over Wi-Fi, encrypted, with no cloud.</p>
      </header>
      <Message error>{error || phone.error?.message}</Message>
      <Card
        title="Phone connection" hint={status?.enabled ? "On. Your phone syncs when both are on the same Wi-Fi." : "Off"}
        action={<Switch label="Phone connection" checked={Boolean(status?.enabled)} disabled={busy || !status} onChange={toggle} />}
      >
        {!status?.enabled && <p className="muted small">Windows may ask to allow FocusAI on your network. Choose private networks only.</p>}
        {status?.enabled && (
          pairing && !paired && left > 0 ? (
            <div className="pairing">
              <img src={pairing.image} alt="Pairing QR code" />
              <ol>
                <li>Open FocusAI on your Android phone.</li>
                <li>Tap <b>Connect to PC</b>.</li>
                <li>Scan this code.</li>
                <li className="muted">Expires in {formatCountdown(left)}. Only scan it with your own phone.</li>
              </ol>
            </div>
          ) : (
            <>
              {paired && <Message>Your phone is connected.</Message>}
              <button type="button" className="button primary" disabled={busy} onClick={() => run(() => showCode(status.devices.length))}>
                Connect a phone
              </button>
            </>
          )
        )}
        {status?.devices.length > 0 && (
          <ul className="list">
            {status.devices.map((device) => (
              <li key={device.id}>
                <div><strong>{device.name}</strong><span className="muted small">Last synced: {formatDateTime(device.last_seen_at)}</span></div>
                <button type="button" className="button" disabled={busy} onClick={() => remove(device)}>Disconnect</button>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card title="Phone today">
        {today?.available ? (
          <>
            <div className="stats">
              <Stat label="Total" value={formatDuration(today.total_seconds)} />
              <Stat label="Distracting" value={formatDuration(today.distracted_seconds)} />
              <Stat label="During focus sessions" value={formatDuration(today.during_focus.seconds)} note={`${today.during_focus.opens} app opens`} />
            </div>
            <AppBars apps={today.top_apps.map((app) => ({ ...app, key: app.package }))} />
          </>
        ) : <Empty icon={Smartphone} title="No phone activity yet">Connect your phone and it will show up here after the first sync.</Empty>}
      </Card>
    </>
  );
}
