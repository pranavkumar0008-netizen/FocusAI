import type { LucideIcon } from "lucide-react";
import { AnimatePresence, type HTMLMotionProps, motion } from "motion/react";
import { type PointerEvent, type ReactNode, useId } from "react";
import type { State } from "../bindings/State";
import { STATE_LABELS } from "../lib/format.ts";
import { rise, SPRING } from "../lib/motion.ts";

type ButtonProps = Omit<HTMLMotionProps<"button">, "children"> & { kind?: "plain" | "primary" | "glass" | "danger"; children: ReactNode };

/** Buttons lift towards the pointer and give when pressed. */
export function Button({ kind = "plain", className = "", children, ...rest }: ButtonProps) {
  return (
    <motion.button
      type="button" className={`button ${kind} ${className}`} transition={SPRING}
      whileHover={rest.disabled ? undefined : { y: -2, scale: 1.02 }} whileTap={rest.disabled ? undefined : { y: 0, scale: 0.94 }}
      {...rest}
    >
      {children}
    </motion.button>
  );
}

function follow(event: PointerEvent<HTMLElement>) {
  const box = event.currentTarget.getBoundingClientRect();
  event.currentTarget.style.setProperty("--x", `${event.clientX - box.left}px`);
  event.currentTarget.style.setProperty("--y", `${event.clientY - box.top}px`);
}

export function Card({ title, hint, action, className = "", children }: {
  title?: string; hint?: string; action?: ReactNode; className?: string; children?: ReactNode;
}) {
  return (
    <motion.section className={`card ${className}`} variants={rise} onPointerMove={follow}>
      {(title || action) && (
        <div className="card-head">
          <div>
            {title && <h2>{title}</h2>}
            {hint && <p className="muted small">{hint}</p>}
          </div>
          {action}
        </div>
      )}
      {children}
    </motion.section>
  );
}

export function PageHead({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <motion.header className="page-head" variants={rise}>
      <h1>{title}</h1>
      {children && <p>{children}</p>}
    </motion.header>
  );
}

export function Stat({ label, value, note }: { label: string; value: ReactNode; note?: string }) {
  return (
    <div className="stat">
      <span className="muted small">{label}</span>
      <strong>{value}</strong>
      {note && <span className="muted small">{note}</span>}
    </div>
  );
}

export function StateTag({ state }: { state: State }) {
  return <span className="tag"><i className={state} aria-hidden="true" />{STATE_LABELS[state]}</span>;
}

export function Empty({ icon: Icon, title, children }: { icon?: LucideIcon; title: string; children: ReactNode }) {
  return (
    <div className="empty">
      {Icon && <Icon size={22} aria-hidden="true" />}
      <strong>{title}</strong>
      <p className="muted">{children}</p>
    </div>
  );
}

export function Message({ error, children }: { error?: boolean; children?: ReactNode }) {
  return (
    <AnimatePresence initial={false}>
      {children && (
        <motion.p
          className={`message ${error ? "error" : ""}`} role={error ? "alert" : "status"}
          initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }}
        >
          {children}
        </motion.p>
      )}
    </AnimatePresence>
  );
}

export function Choice<T extends string | number>({ label, options, value, onChange, disabled }: {
  label: string; options: { value: T; label: string }[]; value: T | null; onChange: (value: T) => void; disabled?: boolean;
}) {
  const id = useId();
  return (
    <div className="choice" role="group" aria-label={label}>
      {options.map((option) => (
        <button key={option.value} type="button" aria-pressed={option.value === value} disabled={disabled} onClick={() => onChange(option.value)}>
          {option.value === value && <motion.i layoutId={id} className="choice-mark" transition={SPRING} />}
          <span>{option.label}</span>
        </button>
      ))}
    </div>
  );
}

export function Switch({ label, checked, onChange, disabled }: {
  label: string; checked: boolean; onChange: (checked: boolean) => void; disabled?: boolean;
}) {
  return (
    <button type="button" role="switch" className="switch" aria-checked={checked} aria-label={label} disabled={disabled} onClick={() => onChange(!checked)}>
      <motion.span layout transition={SPRING} />
    </button>
  );
}
