import { STATE_LABELS } from "../lib/format";

export function Card({ title, hint, action, className = "", children }) {
  return (
    <section className={`card ${className}`}>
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
    </section>
  );
}

export function Stat({ label, value, note }) {
  return (
    <div className="stat">
      <span className="muted small">{label}</span>
      <strong>{value}</strong>
      {note && <span className="muted small">{note}</span>}
    </div>
  );
}

export function StateTag({ state }) {
  return <span className="tag"><i className={state} aria-hidden="true" />{STATE_LABELS[state] || "Unclear"}</span>;
}

export function Empty({ icon: Icon, title, children }) {
  return (
    <div className="empty">
      {Icon && <Icon size={22} aria-hidden="true" />}
      <strong>{title}</strong>
      <p className="muted">{children}</p>
    </div>
  );
}

export function Message({ error, children }) {
  if (!children) return null;
  return <p className={`message ${error ? "error" : ""}`} role={error ? "alert" : "status"}>{children}</p>;
}

export function Choice({ label, options, value, onChange, disabled }) {
  return (
    <div className="choice" role="group" aria-label={label}>
      {options.map((option) => (
        <button
          key={String(option.value)}
          type="button"
          aria-pressed={option.value === value}
          disabled={disabled}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

export function Switch({ label, checked, onChange, disabled }) {
  return (
    <button
      type="button" role="switch" className="switch"
      aria-checked={checked} aria-label={label} disabled={disabled}
      onClick={() => onChange(!checked)}
    >
      <span />
    </button>
  );
}

