import React from "react";

export const SEVERITY_LABEL = {
  high: "Hoch",
  medium: "Mittel",
  low: "Niedrig",
  info: "Info",
};

export const RISK_LABEL = {
  hoch: "Hohes Risiko",
  mittel: "Mittel",
  niedrig: "Niedriges Risiko",
  unbekannt: "Unbekannt",
};

export function Button({ children, onClick, type = "button", variant = "primary", disabled, title, className = "" }) {
  return (
    <button
      type={type}
      className={`btn btn-${variant} ${className}`}
      onClick={onClick}
      disabled={disabled}
      title={title}
    >
      {children}
    </button>
  );
}

export function Card({ title, subtitle, actions, children, className = "" }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <div className="card-head">
          <div>
            {title && <h2>{title}</h2>}
            {subtitle && <p className="muted small">{subtitle}</p>}
          </div>
          {actions && <div className="card-actions">{actions}</div>}
        </div>
      )}
      <div className="card-body">{children}</div>
    </section>
  );
}

export function Notice({ kind = "info", children }) {
  if (!children) return null;
  return <div className={`notice notice-${kind}`}>{children}</div>;
}

export function Spinner({ label = "Lädt …" }) {
  return (
    <div className="loading">
      <span className="spinner" /> <span>{label}</span>
    </div>
  );
}

export function Empty({ children }) {
  return <div className="empty">{children}</div>;
}

export function Field({ label, hint, children, className = "" }) {
  return (
    <label className={`field ${className}`}>
      {label && <span className="field-label">{label}</span>}
      {children}
      {hint && <span className="field-hint">{hint}</span>}
    </label>
  );
}

export function Select({ value, onChange, options, ...rest }) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} {...rest}>
      {options.map((opt) => (
        <option key={opt.value} value={opt.value} disabled={opt.disabled}>
          {opt.label}
        </option>
      ))}
    </select>
  );
}

export function Tabs({ tabs, active, onChange }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((tab) => (
        <button
          key={tab.id}
          type="button"
          role="tab"
          aria-selected={active === tab.id}
          className={`tab ${active === tab.id ? "active" : ""}`}
          onClick={() => onChange(tab.id)}
        >
          {tab.label}
        </button>
      ))}
    </div>
  );
}

export function Modal({ title, onClose, children, footer }) {
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose?.()}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-head">
          <h3>{title}</h3>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Schließen">✕</button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  );
}

export function SeverityBadge({ severity }) {
  return <span className={`badge sev-${severity}`}>{SEVERITY_LABEL[severity] || severity}</span>;
}

export function RiskBadge({ level }) {
  const lvl = level || "unbekannt";
  return <span className={`badge risk-${lvl}`}>{RISK_LABEL[lvl] || lvl}</span>;
}

export function ScoreRing({ score, risk }) {
  const value = score === null || score === undefined ? 0 : Math.max(0, Math.min(100, Number(score)));
  return (
    <div className={`score-ring risk-${risk || "unbekannt"}`} title="Heuristischer Score (nicht rechtsverbindlich)">
      <strong>{score === null || score === undefined ? "–" : value}</strong>
      <span>von 100</span>
    </div>
  );
}

export function CopyButton({ text, label = "Kopieren", disabled }) {
  const [copied, setCopied] = React.useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  }
  return (
    <Button variant="ghost" onClick={copy} disabled={disabled || !text}>
      {copied ? "Kopiert ✓" : label}
    </Button>
  );
}

export function FindingsList({ findings }) {
  if (!findings?.length) {
    return <Empty>Keine Auffälligkeiten gefunden.</Empty>;
  }
  return (
    <ul className="findings">
      {findings.map((f, idx) => (
        <li key={`${f.id}-${idx}`} className={`finding sev-border-${f.severity}`}>
          <div className="finding-head">
            <SeverityBadge severity={f.severity} />
            <strong>{f.title}</strong>
            {f.category && <span className="chip">{f.category}</span>}
          </div>
          {f.detail && <p className="small">{f.detail}</p>}
          {f.law && <p className="small muted">Rechtsbezug: {f.law}</p>}
          {f.evidence?.length > 0 && (
            <div className="evidence">
              {f.evidence.map((ev, i) => (
                <code key={i}>{ev}</code>
              ))}
            </div>
          )}
          {f.recommendation && (
            <p className="small recommendation"><strong>Empfehlung:</strong> {f.recommendation}</p>
          )}
        </li>
      ))}
    </ul>
  );
}
