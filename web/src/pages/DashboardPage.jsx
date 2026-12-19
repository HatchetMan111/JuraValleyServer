import React, { useEffect, useState } from "react";
import { getJSON, formatNumber, formatDate } from "../api.js";
import { Button, Card, Notice, RiskBadge, Spinner } from "../components/ui.jsx";

const MODULE_STATUS = {
  running: ["Aktiv", "ok"],
  stopped: ["Gestoppt", "neutral"],
  not_installed: ["Nicht installiert", "neutral"],
  installing: ["Installiert …", "warn"],
  error: ["Fehler", "bad"],
  external: ["Extern", "info"],
  unavailable: ["Nicht verfügbar", "neutral"],
};

export function moduleStatusMeta(status) {
  const [label, tone] = MODULE_STATUS[status] || [status || "Unbekannt", "neutral"];
  return { label, tone };
}

export default function DashboardPage({ navigate }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  async function load() {
    setLoading(true);
    setError("");
    try {
      setData(await getJSON("/api/dashboard"));
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { load(); }, []);

  if (loading && !data) return <Spinner label="Dashboard wird geladen …" />;
  if (error && !data) return <Notice kind="error">{error}</Notice>;
  if (!data) return null;

  const stats = data.stats || {};
  const services = data.services || {};
  const providers = data.providers || {};

  return (
    <div className="page">
      <section className="hero">
        <div>
          <p className="eyebrow">Recht · Steuer · Compliance</p>
          <h1>Willkommen bei JuraValley</h1>
          <p className="hero-sub">
            Ein Portal für offene Rechts- und Steuerprojekte: Urteile & Gesetze durchsuchen, E-Rechnungen prüfen,
            Websites und GitHub-Repos auf rechtliche Auffälligkeiten untersuchen – und alles per Chat mit
            OpenRouter oder Ollama befragen.
          </p>
        </div>
        <div className="hero-actions">
          <Button onClick={() => navigate("checks", { tab: "website" })}>Website prüfen</Button>
          <Button variant="ghost" onClick={() => navigate("checks", { tab: "repo" })}>GitHub-Repo prüfen</Button>
          <Button variant="ghost" onClick={() => navigate("chat")}>Frag die Daten</Button>
        </div>
      </section>

      {data.old_error && (
        <Notice kind="warn">Open Legal Data: {data.old_error}</Notice>
      )}

      <div className="stat-grid">
        <button type="button" className="stat-card" onClick={() => navigate("legal", { tab: "cases" })}>
          <span className="stat-label">Urteile & Entscheidungen</span>
          <strong>{stats.cases_total != null ? formatNumber(stats.cases_total) : "–"}</strong>
          <span className="small muted">Open Legal Data</span>
        </button>
        <button type="button" className="stat-card" onClick={() => navigate("legal", { tab: "laws" })}>
          <span className="stat-label">Gesetzesabschnitte</span>
          <strong>{stats.laws_sections_total != null ? formatNumber(stats.laws_sections_total) : "–"}</strong>
          <span className="small muted">Open Legal Data</span>
        </button>
        <button type="button" className="stat-card" onClick={() => navigate("legal", { tab: "toc" })}>
          <span className="stat-label">Amtliche Gesetze (A–Z)</span>
          <strong>{stats.law_toc_count ? formatNumber(stats.law_toc_count) : "–"}</strong>
          <span className="small muted">gesetze-im-internet.de</span>
        </button>
        <button type="button" className="stat-card" onClick={() => navigate("reports")}>
          <span className="stat-label">Prüfberichte</span>
          <strong>{formatNumber(stats.reports_total || 0)}</strong>
          <span className="small muted">Website & Repository</span>
        </button>
      </div>

      <div className="two-col">
        <Card title="Dienste & Module" subtitle="Status der eingebauten Werkzeuge">
          <div className="status-list">
            <div className="status-row">
              <span>KoSIT E-Rechnung</span>
              <span className={`badge ${services.kosit?.ready ? "sev-info" : "sev-high"}`}>
                {services.kosit?.ready ? "bereit" : "nicht verfügbar"}
              </span>
            </div>
            <div className="status-row">
              <span>Steuerrechner (GETTSIM)</span>
              <span className={`badge ${services.tax?.available ? "sev-info" : "sev-medium"}`}>
                {services.tax?.available ? `bereit${services.tax.version ? ` · ${services.tax.version}` : ""}` : "nicht installiert"}
              </span>
            </div>
            <div className="status-row">
              <span>Docker (optionale Module)</span>
              <span className={`badge ${services.docker?.available ? "sev-info" : "sev-medium"}`}>
                {services.docker?.available ? "verfügbar" : "nicht verfügbar"}
              </span>
            </div>
            <div className="status-row">
              <span>OpenRouter</span>
              <span className={`badge ${providers.openrouter_configured ? "sev-info" : "sev-low"}`}>
                {providers.openrouter_configured ? `konfiguriert${providers.openrouter_model ? ` · ${providers.openrouter_model}` : ""}` : "kein Key"}
              </span>
            </div>
            <div className="status-row">
              <span>Ollama (LAN)</span>
              <span className={`badge ${providers.ollama_configured ? "sev-info" : "sev-low"}`}>
                {providers.ollama_configured ? providers.ollama_url : "nicht konfiguriert"}
              </span>
            </div>
          </div>
          <div className="row gap wrap" style={{ marginTop: "0.9rem" }}>
            <Button variant="ghost" onClick={() => navigate("settings")}>Einstellungen</Button>
            <Button variant="ghost" onClick={() => navigate("modules")}>Module ({stats.modules_running || 0}/{stats.modules_total || 0} aktiv)</Button>
            <Button variant="ghost" onClick={load}>Aktualisieren</Button>
          </div>
        </Card>

        <Card title="Module" subtitle="Optionale Open-Source-Anwendungen">
          <div className="module-mini-grid">
            {(data.modules || []).map((m) => {
              const meta = moduleStatusMeta(m.status);
              return (
                <button key={m.id} type="button" className="module-mini" onClick={() => navigate("modules")}>
                  <div className="row space-between">
                    <strong>{m.name}</strong>
                    <span className={`badge tone-${meta.tone}`}>{meta.label}</span>
                  </div>
                  <span className="small muted">{m.category}</span>
                </button>
              );
            })}
          </div>
        </Card>
      </div>

      <Card
        title="Letzte Prüfberichte"
        actions={<Button variant="ghost" onClick={() => navigate("reports")}>Alle Berichte</Button>}
      >
        {data.recent_reports?.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>#</th><th>Art</th><th>Ziel</th><th>Ergebnis</th><th>Datum</th></tr>
              </thead>
              <tbody>
                {data.recent_reports.map((r) => (
                  <tr key={r.id} className="clickable" onClick={() => navigate("reports", { reportId: r.id })}>
                    <td>{r.id}</td>
                    <td>{r.kind === "website" ? "Website" : "Repo"}</td>
                    <td className="truncate">{r.target}</td>
                    <td><RiskBadge level={r.risk_level} /> <span className="small muted">Score {r.score ?? "–"}</span></td>
                    <td className="small">{formatDate(r.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="muted small">Noch keine Prüfberichte. Starte einen Website- oder Repository-Check.</p>
        )}
      </Card>
    </div>
  );
}
