import { useEffect, useState } from "react";
import { BarChart3, House, LayoutGrid, Mic, Settings as Gear, Smartphone, Timer as TimerIcon } from "lucide-react";
import { getLiveFocusAssessment } from "./focusStatus";
import { useNow, usePolling } from "./hooks/usePolling";
import { useSession } from "./hooks/useSession";
import { useVoice } from "./hooks/useVoice";
import { postJson } from "./lib/api";
import { FocusMode } from "./components/FocusMode";
import { SCENES, sceneForHour } from "./lib/scenes";
import { Categories } from "./pages/Categories";
import { Focus } from "./pages/Focus";
import { Insights } from "./pages/Insights";
import { Phone } from "./pages/Phone";
import { Settings } from "./pages/Settings";
import { Today } from "./pages/Today";
import { Voice } from "./pages/Voice";
import "./App.css";

const titleCase = (text) => text[0].toUpperCase() + text.slice(1);
const SCENE_OPTIONS = ["auto", ...SCENES].map((value) => ({
  value, label: value === "auto" ? "Match the time" : titleCase(value),
}));

const PAGES = [
  { id: "today", label: "Today", icon: House },
  { id: "focus", label: "Focus", icon: TimerIcon },
  { id: "insights", label: "Insights", icon: BarChart3 },
  { id: "categories", label: "Apps & sites", icon: LayoutGrid },
  { id: "phone", label: "Phone", icon: Smartphone },
  { id: "voice", label: "Voice", icon: Mic },
  { id: "settings", label: "Settings", icon: Gear },
];

/** Keep the page in the address so reload and Back work. */
function usePage() {
  const read = () => {
    const id = window.location.hash.slice(1);
    return PAGES.some((item) => item.id === id) ? id : "today";
  };
  const [page, setPage] = useState(read);
  useEffect(() => {
    const update = () => setPage(read());
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  return [page, (id) => { window.location.hash = id; }];
}

function useTheme() {
  const [theme, setTheme] = useState(() => localStorage.getItem("focusai-theme") || "system");
  useEffect(() => {
    localStorage.setItem("focusai-theme", theme);
    if (theme === "system") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = theme;
  }, [theme]);
  return [theme, setTheme];
}

function usePrivacy(onMonitoringChanged) {
  const { data, error: loadError, refresh, replace } = usePolling("/api/privacy", 30000);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const change = async (action) => {
    setSaving(true);
    setError("");
    try {
      await action();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setSaving(false);
    }
  };
  const update = (values) => change(async () => replace(await postJson("/api/privacy", values)));
  return {
    settings: data,
    saving,
    error: error || loadError?.message || "",
    update,
    setDefaultMinutes: (minutes) => update({ default_focus_duration_minutes: minutes }),
    setMonitoring: (enabled) => change(async () => {
      await postJson("/api/monitoring", { enabled });
      await refresh();
      onMonitoringChanged();
    }),
  };
}

export default function App() {
  const [page, setPage] = usePage();
  const [theme, setTheme] = useTheme();
  const [sceneChoice, setSceneChoice] = useState(() => localStorage.getItem("focusai-scene") || "auto");
  const [fullScreen, setFullScreen] = useState(false);
  const activity = usePolling("/api/activity", 3000);
  const stats = usePolling("/api/today-stats", 5000);
  const sessions = usePolling("/api/sessions", 10000);
  const trends = usePolling("/api/trends", 30000);
  const intervention = usePolling("/api/intervention", 45000);
  const phone = usePolling("/api/devices", 5000);
  const desktop = usePolling("/api/desktop", 600000);
  const session = useSession();
  const voice = useVoice();
  const privacy = usePrivacy(activity.refresh);
  const now = useNow();

  const refreshHistory = () => {
    [activity, stats, sessions, trends, phone].forEach((source) => source.refresh());
  };
  const data = { activity, stats, sessions, trends, intervention, phone, refreshHistory };

  const assessment = getLiveFocusAssessment({
    activity: activity.data,
    backendOnline: !activity.error,
    monitoringEnabled: privacy.settings?.monitoring_enabled,
    loading: !activity.data && !activity.error,
    now,
  });

  const scene = SCENES.includes(sceneChoice) ? sceneChoice : sceneForHour(new Date(now).getHours());
  const chooseScene = (value) => {
    localStorage.setItem("focusai-scene", value);
    setSceneChoice(value);
  };
  const shared = { data, session, privacy, now, scene, openFocus: () => setFullScreen(true) };
  const monitoring = privacy.settings?.monitoring_enabled;

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand"><span aria-hidden="true" /><b>FocusAI</b></div>
        <nav aria-label="Main">
          {PAGES.map(({ id, label, icon: Icon }) => (
            <button key={id} type="button" aria-label={label} title={label} aria-current={page === id ? "page" : undefined} onClick={() => setPage(id)}>
              <Icon size={18} aria-hidden="true" /><span>{label}</span>
            </button>
          ))}
        </nav>
        <div className="devices" role="status">
          <p><i className={activity.error ? "off" : monitoring ? "on" : ""} aria-hidden="true" />PC<span>{activity.error ? "Not responding" : monitoring ? "Monitoring" : "Paused"}</span></p>
          <p><i className={phone.data?.enabled && phone.data.devices.length ? "on" : ""} aria-hidden="true" />Phone<span>{!phone.data?.devices?.length ? "Not connected" : phone.data.enabled ? "Sync on" : "Sync off"}</span></p>
        </div>
      </aside>
      <main key={page}>
        {page === "today" && <Today {...shared} assessment={assessment} goTo={setPage} />}
        {page === "focus" && <Focus {...shared} />}
        {page === "insights" && <Insights trends={trends} />}
        {page === "categories" && <Categories data={data} />}
        {page === "phone" && <Phone phone={phone} />}
        {page === "voice" && <Voice voice={voice} />}
        {page === "settings" && <Settings privacy={privacy} theme={theme} setTheme={setTheme} data={data} desktop={desktop} scene={sceneChoice} setScene={chooseScene} sceneOptions={SCENE_OPTIONS} />}
      </main>
      {fullScreen && session.active && <FocusMode session={session} now={now} onClose={() => setFullScreen(false)} />}
    </div>
  );
}
