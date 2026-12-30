import { BarChart3, Compass, House, LayoutGrid, type LucideIcon, Settings as Gear, Smartphone, Timer as TimerIcon } from "lucide-react";
import { AnimatePresence, motion, MotionConfig } from "motion/react";
import { useCallback, useEffect, useLayoutEffect, useState } from "react";
import { flushSync } from "react-dom";
import { ClickEffects } from "./components/ClickEffects.tsx";
import { Celebration, FocusMode } from "./components/FocusMode.tsx";
import { Landscape } from "./components/Landscape.tsx";
import { TitleBar } from "./components/TitleBar.tsx";
import { Tour, Welcome } from "./components/Tour.tsx";
import { useData, useNow, useStored } from "./hooks/useData.ts";
import { useLive } from "./hooks/useLive.ts";
import { useScenery } from "./hooks/useScenery.ts";
import { usePreferences } from "./hooks/usePreferences.ts";
import { api } from "./lib/api.ts";
import { secondsLeft } from "./lib/format.ts";
import { type Motion, MOTIONS, type Theme, THEMES } from "./lib/look.ts";
import { SCENES, sceneMinute, sessionMinute } from "./lib/sky.ts";
import { Categories } from "./pages/Categories.tsx";
import { Coach } from "./pages/Coach.tsx";
import { Focus } from "./pages/Focus.tsx";
import { Insights } from "./pages/Insights.tsx";
import { Phone } from "./pages/Phone.tsx";
import { Settings } from "./pages/Settings.tsx";
import { Today } from "./pages/Today.tsx";
import "./App.css";

const PAGES: { id: string; label: string; icon: LucideIcon }[] = [
  { id: "today", label: "Today", icon: House },
  { id: "focus", label: "Focus", icon: TimerIcon },
  { id: "coach", label: "Coach", icon: Compass },
  { id: "insights", label: "Insights", icon: BarChart3 },
  { id: "categories", label: "Apps & sites", icon: LayoutGrid },
  { id: "phone", label: "Phone", icon: Smartphone },
  { id: "settings", label: "Settings", icon: Gear },
];

/** Keep the page in the address so reloading returns to it. */
function usePage() {
  const read = () => PAGES.find((item) => item.id === location.hash.slice(1))?.id ?? "today";
  const [page, setPage] = useState(read);
  useEffect(() => {
    const update = () => {
      setPage(read());
      document.querySelector(".app")?.scrollTo({ top: 0 });
    };
    addEventListener("hashchange", update);
    return () => removeEventListener("hashchange", update);
  }, []);
  return [page, (id: string) => { location.hash = id; }] as const;
}

function useMedia(query: string) {
  const [matches, setMatches] = useState(() => matchMedia(query).matches);
  useEffect(() => {
    const media = matchMedia(query);
    const update = () => setMatches(media.matches);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, [query]);
  return matches;
}

/** Light, dark, landscape and animation choices, applied to the whole window. */
function useLook() {
  const [theme, saveTheme] = useStored<Theme>("focusai-theme", THEMES.map(({ value }) => value), "system");
  const [scene, setScene] = useStored("focusai-scene", SCENES.map(({ value }) => value), "auto");
  const [motionChoice, setMotion] = useStored<Motion>("focusai-motion", MOTIONS.map(({ value }) => value), "system");
  const prefersDark = useMedia("(prefers-color-scheme: dark)");
  const prefersStill = useMedia("(prefers-reduced-motion: reduce)");
  const still = motionChoice === "off" || (motionChoice === "system" && prefersStill);
  const shown = theme === "system" ? (prefersDark ? "dark" : "light") : theme;

  // Set before drawing, so nothing flashes in the wrong theme.
  useLayoutEffect(() => {
    document.documentElement.dataset.theme = shown;
    document.documentElement.dataset.motion = still ? "off" : "on";
  }, [shown, still]);

  const setTheme = (next: Theme) => {
    // The new theme spreads across the window like light.
    if (still || !document.startViewTransition) saveTheme(next);
    else document.startViewTransition(() => flushSync(() => saveTheme(next)));
  };
  return { theme, setTheme, scene, setScene, motion: motionChoice, setMotion, still };
}

function Sidebar({ page, goTo, pc, phone }: { page: string; goTo: (id: string) => void; pc: [string, string]; phone: [string, string] }) {
  return (
    <aside className="sidebar">
      <div className="brand" data-tauri-drag-region><span aria-hidden="true" /><b>FocusAI</b></div>
      <nav aria-label="Main">
        {PAGES.map(({ id, label, icon: Icon }) => (
          <motion.button key={id} type="button" aria-label={label} title={label} aria-current={page === id ? "page" : undefined} onClick={() => goTo(id)} whileTap={{ scale: 0.95 }}>
            {page === id && <motion.i layoutId="page" className="nav-mark" transition={{ type: "spring", stiffness: 360, damping: 30 }} />}
            <Icon size={18} aria-hidden="true" /><span>{label}</span>
          </motion.button>
        ))}
      </nav>
      <div className="devices" role="status">
        {[["PC", ...pc], ["Phone", ...phone]].map(([name, tone, text]) => (
          <p key={name}><i className={tone} aria-hidden="true" />{name}<span>{text}</span></p>
        ))}
      </div>
    </aside>
  );
}

const enter = { hidden: {}, shown: { transition: { staggerChildren: 0.07 } } };

export default function App() {
  const [page, goTo] = usePage();
  const look = useLook();
  useScenery(!look.still);
  const timer = useLive();
  const preferences = usePreferences();
  const day = useData(api.day, 5_000);
  const insights = useData(api.insights, 60_000);
  const sessions = useData(api.sessions, 60_000);
  const phone = useData(api.phone, 5_000);
  // The session being shown full screen, so the next one starts in the window.
  const [fullScreen, setFullScreen] = useState<number | null>(null);
  const closeFocus = useCallback(() => setFullScreen(null), []);
  // New users are welcomed once. Settings can start it again.
  const [met, setMet] = useStored("focusai-guide", ["new", "seen"], "new");
  const [guide, setGuide] = useState<"welcome" | "tour" | null>(met === "seen" ? null : "welcome");
  const endGuide = () => { setMet("seen"); setGuide(null); };

  const { live } = timer;
  const session = live?.session ?? null;
  const finished = live?.finished ?? null;
  const { refresh: refreshDay } = day;
  const { refresh: refreshInsights } = insights;
  const { refresh: refreshSessions } = sessions;
  const refreshHistory = useCallback(() => { void refreshDay(); void refreshInsights(); }, [refreshDay, refreshInsights]);
  // The last words of a voice session can still change its score.
  useEffect(() => { void refreshSessions(); }, [refreshSessions, session?.id, finished?.id, finished?.score]);

  const focusing = session !== null && fullScreen === session.id;
  const welcoming = guide === "welcome" && preferences.data !== null && !focusing;
  const touring = guide === "tour" && !focusing;
  const now = useNow(focusing ? 1000 : 30_000);
  const progress = session ? 1 - secondsLeft(session.ends_at, now) / Math.max(1, session.planned_seconds) : 0;
  const minute = focusing ? sessionMinute(session.kind === "focus", progress) : sceneMinute(look.scene, new Date(now));
  const openFocus = () => void api.live().then((value) => setFullScreen(value.session?.id ?? null));
  const startTour = () => { goTo("today"); setGuide("tour"); };
  const startFirstSession = async () => {
    endGuide();
    if (await timer.startFocus(preferences.data?.focus_minutes ?? 25)) openFocus();
  };
  const shared = { timer, day, preferences, goTo, refreshHistory, openFocus };

  const pcStatus: [string, string] = !live ? ["", "Starting"] : live.status === "paused" ? ["", "Paused"] : ["on", live.status === "away" ? "Away" : "Monitoring"];
  const phoneStatus: [string, string] = !phone.data?.devices.length ? ["", "Not connected"] : phone.data.enabled ? ["on", "Sync on"] : ["", "Sync off"];

  return (
    <MotionConfig reducedMotion={look.still ? "always" : "never"}>
      <Landscape minute={Math.round(minute * 2) / 2} lit={session?.kind === "focus"} still={look.still} open={focusing || welcoming} />
      <div className={`app ${focusing || welcoming ? "hushed" : ""}`} inert={focusing || welcoming || touring}>
        <Sidebar page={page} goTo={goTo} pc={pcStatus} phone={phoneStatus} />
        <AnimatePresence mode="wait" initial>
          <motion.main key={page} variants={enter} initial="hidden" animate="shown" exit={{ opacity: 0, y: -14, transition: { duration: 0.14 } }}>
            {page === "today" && <Today {...shared} />}
            {page === "focus" && <Focus {...shared} sessions={sessions} />}
            {page === "coach" && <Coach />}
            {page === "insights" && <Insights insights={insights} />}
            {page === "categories" && <Categories refreshHistory={refreshHistory} />}
            {page === "phone" && <Phone phone={phone} day={day} refreshHistory={refreshHistory} />}
            {page === "settings" && <Settings preferences={preferences} look={look} refreshHistory={refreshHistory} onGuide={() => setGuide("welcome")} />}
          </motion.main>
        </AnimatePresence>
      </div>
      <AnimatePresence>{focusing && <FocusMode key="focus" session={session} timer={timer} now={now} onClose={closeFocus} />}</AnimatePresence>
      <AnimatePresence>
        {welcoming && <Welcome key="welcome" preferences={preferences} onTour={startTour} onSkip={endGuide} />}
        {touring && <Tour key="tour" goTo={goTo} canStart={!session} onStart={startFirstSession} onClose={endGuide} />}
      </AnimatePresence>
      {finished?.completed && !look.still && <Celebration key={finished.id} />}
      <TitleBar />
      <ClickEffects enabled={!look.still} />
    </MotionConfig>
  );
}
