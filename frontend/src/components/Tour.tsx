import { ArrowLeft, ArrowRight, Play } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { type RefObject, useEffect, useRef, useState } from "react";
import type { Preferred } from "../hooks/usePreferences.ts";
import { type Box, placeCard, STOPS } from "../lib/tour.ts";
import { Button, Message } from "./ui.tsx";

const GLIDE = { type: "spring", stiffness: 150, damping: 22 } as const;
const PADDING = 10;

/** Find a part of the page, and follow it while the page settles. */
function useSpot(selector: string, card: RefObject<HTMLElement | null>) {
  const [spot, setSpot] = useState<{ light: Box | null; card: { x: number; y: number } } | null>(null);
  useEffect(() => {
    let frame = 0;
    let last = "";
    let scrolled = false;
    const look = () => {
      frame = requestAnimationFrame(look);
      const view = { width: window.innerWidth, height: window.innerHeight };
      const element = document.querySelector(selector);
      if (element && !scrolled) {
        scrolled = true;
        const { top, bottom } = element.getBoundingClientRect();
        if (top < 0 || bottom > view.height) element.scrollIntoView({ block: "center" });
      }
      const box = element?.getBoundingClientRect();
      const light = box ? { x: box.x - PADDING, y: box.y - PADDING, width: box.width + PADDING * 2, height: box.height + PADDING * 2 } : null;
      const size = { width: card.current?.offsetWidth ?? 360, height: card.current?.offsetHeight ?? 240 };
      const next = { light, card: placeCard(light, size, view) };
      const key = JSON.stringify(next, (_, value) => (typeof value === "number" ? Math.round(value) : value));
      if (key === last) return;
      last = key;
      setSpot(next);
    };
    look();
    return () => cancelAnimationFrame(frame);
  }, [selector, card]);
  return spot;
}

/** Right and left arrows move through the tour, and Escape leaves it. */
function useKeys(keys: Record<string, () => void>) {
  const latest = useRef(keys);
  useEffect(() => { latest.current = keys; });
  useEffect(() => {
    const press = (event: KeyboardEvent) => latest.current[event.key]?.();
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, []);
}

/** The first two screens: what FocusAI is, and the one choice it needs. */
export function Welcome({ preferences, onTour, onSkip }: { preferences: Preferred; onTour: () => void; onSkip: () => void }) {
  const [asking, setAsking] = useState(false);
  const on = preferences.data?.monitoring === true;
  useKeys({ Escape: onSkip });
  const turnOn = async () => { if (await preferences.update({ monitoring: true })) onTour(); };
  return (
    <motion.div className="welcome" role="dialog" aria-modal="true" aria-labelledby="welcome-title" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.4 }}>
      <AnimatePresence mode="wait">
        <motion.div key={asking ? "ask" : "hello"} className="welcome-copy" initial={{ opacity: 0, y: 44 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -24, transition: { duration: 0.18 } }} transition={GLIDE}>
          {asking ? (
            <>
              <h1 id="welcome-title">Can FocusAI see which app you use?</h1>
              <p>It notes the app, its window title and the time, so it can show you where your day went.</p>
              <p>It never sees what you type or click, and everything is stored on this PC. You can pause it at any time.</p>
              <div className="row">
                {on
                  ? <Button kind="primary" className="large" autoFocus onClick={onTour}>It's already on. Continue <ArrowRight size={17} /></Button>
                  : <Button kind="primary" className="large" autoFocus disabled={preferences.busy} onClick={turnOn}>Turn on monitoring</Button>}
                {!on && <Button kind="glass" className="large" onClick={onTour}>Not now</Button>}
              </div>
              <Message error>{preferences.error}</Message>
            </>
          ) : (
            <>
              <h1 id="welcome-title">Welcome to FocusAI</h1>
              <p>See where your time goes, and protect the time that matters. Here is a one minute look around.</p>
              <div className="row">
                <Button kind="primary" className="large" autoFocus onClick={() => setAsking(true)}>Show me <ArrowRight size={17} /></Button>
                <Button kind="glass" className="large" onClick={onSkip}>Skip</Button>
              </div>
            </>
          )}
        </motion.div>
      </AnimatePresence>
    </motion.div>
  );
}

/** Walks through the real screens, lighting up one part at a time. */
export function Tour({ goTo, canStart, onStart, onClose }: { goTo: (page: string) => void; canStart: boolean; onStart: () => void; onClose: () => void }) {
  const [index, setIndex] = useState(0);
  const card = useRef<HTMLDivElement>(null);
  const stop = STOPS[index]!;
  const last = index === STOPS.length - 1;
  const spot = useSpot(stop.target, card);
  const move = (to: number) => {
    const next = STOPS[to];
    if (!next) return;
    goTo(next.page);
    setIndex(to);
  };
  useKeys({ ArrowRight: () => move(index + 1), ArrowLeft: () => move(index - 1), Escape: onClose });

  const light = spot?.light ?? { x: window.innerWidth / 2, y: window.innerHeight / 2, width: 0, height: 0 };
  return (
    <motion.div className="tour" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.3 }}>
      <motion.i className="tour-light" initial={false} animate={{ ...light, borderRadius: stop.round ? Math.max(light.width, light.height) / 2 : 26 }} transition={GLIDE} aria-hidden="true" />
      <motion.div ref={card} className="tour-card" role="dialog" aria-modal="true" aria-labelledby="tour-title" aria-describedby="tour-text" initial={false} animate={spot?.card ?? {}} transition={GLIDE}>
        <AnimatePresence mode="wait" initial={false}>
          <motion.div key={index} className="tour-copy" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, transition: { duration: 0.1 } }}>
            <h2 id="tour-title">{stop.title}</h2>
            <p id="tour-text">{stop.text}</p>
            {stop.legend && (
              <p className="tour-legend"><span><i className="focused" />Focus</span><span><i className="neutral" />Neutral</span><span><i className="distracted" />Distracting</span></p>
            )}
            <div className="row">
              {last ? (
                <>
                  {canStart && <Button kind="primary" autoFocus onClick={onStart}><Play size={15} fill="currentColor" />Start my first session</Button>}
                  <Button kind={canStart ? "plain" : "primary"} autoFocus={!canStart} onClick={onClose}>Done</Button>
                </>
              ) : (
                <>
                  <Button kind="primary" autoFocus onClick={() => move(index + 1)}>Next <ArrowRight size={16} /></Button>
                  {index > 0 && <Button aria-label="Back" onClick={() => move(index - 1)}><ArrowLeft size={16} /></Button>}
                  <button type="button" className="link tour-skip" onClick={onClose}>Skip</button>
                </>
              )}
            </div>
          </motion.div>
        </AnimatePresence>
        <div className="tour-steps" role="img" aria-label={`Step ${index + 1} of ${STOPS.length}`}>
          {STOPS.map((item, at) => <i key={item.title} className={at <= index ? "on" : ""} />)}
        </div>
      </motion.div>
    </motion.div>
  );
}
