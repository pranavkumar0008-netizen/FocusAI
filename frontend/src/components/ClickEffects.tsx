import { useEffect, useRef } from "react";

const SPARKS = 9;
const EASE = "cubic-bezier(0.25, 0.6, 0.45, 1)";

/** A ring and a few sparks of sunlight wherever you click. */
export function ClickEffects({ enabled }: { enabled: boolean }) {
  const layer = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!enabled) return;
    const add = (kind: string, event: PointerEvent, frames: Keyframe[], duration: number) => {
      const mark = document.createElement("i");
      mark.className = kind;
      mark.style.left = `${event.clientX}px`;
      mark.style.top = `${event.clientY}px`;
      layer.current?.append(mark);
      const done = () => mark.remove();
      mark.animate(frames, { duration, easing: EASE }).finished.then(done, done);
    };
    const press = (event: PointerEvent) => {
      if (event.button !== 0 || !(event.target instanceof Element)) return;
      const control = event.target.closest("button, a, input, [role=switch]");
      if (control instanceof HTMLButtonElement && control.disabled) return;
      add("click-ring", event, [
        { transform: "translate(-50%, -50%) scale(0.15)", opacity: 1 },
        { opacity: 1, offset: 0.55 },
        { transform: `translate(-50%, -50%) scale(${control ? 1.7 : 1})`, opacity: 0 },
      ], 750);
      if (!control) return;
      const turn = Math.random() * Math.PI;
      for (let index = 0; index < SPARKS; index += 1) {
        const angle = turn + (index / SPARKS) * Math.PI * 2;
        const reach = 34 + Math.random() * 34;
        const end = `translate(calc(-50% + ${Math.cos(angle) * reach}px), calc(-50% + ${Math.sin(angle) * reach}px))`;
        add("click-spark", event, [
          { transform: "translate(-50%, -50%) scale(1)", opacity: 1 },
          { opacity: 1, offset: 0.65 },
          { transform: `${end} scale(0.2)`, opacity: 0 },
        ], 650 + Math.random() * 300);
      }
    };
    window.addEventListener("pointerdown", press, { passive: true });
    return () => window.removeEventListener("pointerdown", press);
  }, [enabled]);
  return <div ref={layer} className="click-layer" aria-hidden="true" />;
}
