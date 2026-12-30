import { useEffect } from "react";

const FRAME = 1000 / 24;

const isScenery = (animation: Animation) =>
  animation instanceof CSSAnimation && animation.effect?.getTiming().iterations === Infinity;

/**
 * Moves the endless animations (clouds, fireflies, glows) at a gentle pace.
 *
 * Left alone, the browser redraws them as often as the screen refreshes, which
 * kept more than a whole processor core busy on a 120 Hz laptop. They also rest
 * while another window is in use. Everything else still runs at full speed.
 */
export function useScenery(enabled: boolean) {
  useEffect(() => {
    if (!enabled) return;
    let timer = 0;
    let last = 0;
    let checked = -Infinity;
    let scenery: { animation: Animation; time: number }[] = [];
    // Finding the animations makes the browser work out the page's styles, so
    // look for new ones only once a second.
    const find = () => {
      const known = new Map(scenery.map((item) => [item.animation, item]));
      const running = document.getAnimations().filter(isScenery);
      scenery = running.map((animation) => known.get(animation) ?? { animation, time: Number(animation.currentTime ?? 0) });
      for (const { animation } of scenery) if (!known.has(animation)) animation.pause();
    };
    const step = () => {
      const now = performance.now();
      const passed = Math.min(now - last, 100);
      last = now;
      if (now - checked > 1000) {
        checked = now;
        find();
      }
      for (const item of scenery) {
        // Setting the time of a cancelled animation would bring it back.
        if (item.animation.currentTime === null) continue;
        item.time += passed;
        item.animation.currentTime = item.time;
      }
    };
    const update = () => {
      window.clearInterval(timer);
      last = performance.now();
      step();
      if (document.hasFocus()) timer = window.setInterval(step, FRAME);
    };
    update();
    window.addEventListener("focus", update);
    window.addEventListener("blur", update);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", update);
      window.removeEventListener("blur", update);
    };
  }, [enabled]);
}
