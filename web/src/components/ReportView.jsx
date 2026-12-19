import React from "react";
import {
  Card,
  CopyButton,
  FindingsList,
  RiskBadge,
  ScoreRing,
} from "./ui.jsx";
import { formatDate, formatNumber } from "../api.js";

function reportToMarkdown(report) {
  const lines = [];
  lines.push(`# Prüfbericht #${report.id}: ${report.target}`);
  lines.push("");
  lines.push(`- Art: ${report.kind === "website" ? "Website" : "GitHub-Repository"}`);
  lines.push(`- Geprüft: ${formatDate(report.checked_at || report.created_at)}`);
  lines.push(`- Score: ${report.score ?? "–"}/100 (${report.risk_level || "unbekannt"})`);
  lines.push(`- Zusammenfassung: ${report.summary || ""}`);
  lines.push("");
  if (report.llm?.summary) {
    lines.push("## KI-Einschätzung");
    lines.push(report.llm.summary);
    if (report.llm.recommendations?.length) {
      for (const r of report.llm.recommendations) lines.push(`- ${r}`);
    }
    lines.push("");
  }
  lines.push("## Findings");
  for (const f of report.findings || []) {
    lines.push(`- [${f.severity}] ${f.title}${f.law ? ` (${f.law})` : ""}`);
    if (f.detail) lines.push(`  ${f.detail}`);
    if (f.recommendation) lines.push(`  Empfehlung: ${f.recommendation}`);
  }
  lines.push("");
  lines.push(`_${report.disclaimer || "Automatisierte Vorprüfung – keine Rechtsberatung."}_`);
  return lines.join("\n");
}

function LlmBox({ llm }) {
  return (
    <Card title="KI-Einschätzung" subtitle={llm.used ? `${llm.provider} · ${llm.model}` : "Nicht verfügbar"}>
      {llm.used ? (
        <>
          {llm.summary && <p>{llm.summary}</p>}
          {llm.recommendations?.length > 0 && (
            <ul className="rec-list">
              {llm.recommendations.map((r, i) => <li key={i}>{r}</li>)}
            </ul>
          )}
          {llm.risk_level && <p className="small muted">KI-Risikoeinschätzung: {llm.risk_level}</p>}
        </>
      ) : (
        <p className="muted small">{llm.error || "Keine KI-Bewertung."}</p>
      )}
      <p className="small muted">KI-Bewertungen sind unverbindlich und können Fehler enthalten.</p>
    </Card>
  );
}

function WebsiteExtras({ report }) {
  return (
    <>
      {(report.pages?.length > 0 || report.trackers?.length > 0 || report.cookies?.length > 0) && (
        <Card title="Analyse-Details">
          {report.pages?.length > 0 && (
            <div className="detail-block">
              <h4>Geprüfte Seiten ({report.pages.length})</h4>
              <ul className="link-list">
                {report.pages.map((p, i) => (
                  <li key={i}>
                    <span className="chip">{p.role || "seite"}</span>{" "}
                    <a href={p.url} target="_blank" rel="noreferrer">{p.url}</a>{" "}
                    <span className="muted small">HTTP {p.status}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {report.trackers?.length > 0 && (
            <div className="detail-block">
              <h4>Erkannte Dienste</h4>
              <div className="table-wrap">
                <table>
                  <thead><tr><th>Dienst</th><th>Schwere</th><th>Hosts</th></tr></thead>
                  <tbody>
                    {report.trackers.map((t, i) => (
                      <tr key={i}>
                        <td>{t.name}</td>
                        <td><span className={`badge sev-${t.severity}`}>{t.severity}</span></td>
                        <td className="small">{t.hosts?.join(", ")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
          {report.cookies?.length > 0 && (
            <div className="detail-block">
              <h4>Cookies beim Erstaufruf</h4>
              <div className="evidence">{report.cookies.map((c, i) => <code key={i}>{c}</code>)}</div>
            </div>
          )}
        </Card>
      )}
      {report.impressum?.checks && Object.keys(report.impressum.checks).length > 0 && (
        <Card title="Impressum-Check (Heuristik)">
          <div className="check-grid">
            {Object.entries(report.impressum.checks).map(([key, val]) => (
              <div key={key} className={`check-item ${val ? "ok" : "miss"}`}>
                <span>{val ? "✓" : "✗"}</span> {key}
              </div>
            ))}
          </div>
        </Card>
      )}
    </>
  );
}

function RepoExtras({ report }) {
  const repo = report.repo || {};
  const deps = report.dependencies || {};
  const counts = deps.counts || {};
  return (
    <>
      <Card title="Repository" subtitle={repo.description || ""}>
        <div className="kv-grid">
          <div><span className="muted small">Name</span><strong>{repo.full_name}</strong></div>
          <div><span className="muted small">Lizenz</span><strong>{repo.license_spdx || repo.license_name || "nicht erkannt"}</strong></div>
          <div><span className="muted small">Sprache</span><strong>{repo.language || "–"}</strong></div>
          <div><span className="muted small">Stars / Forks</span><strong>{formatNumber(repo.stars)} / {formatNumber(repo.forks)}</strong></div>
          <div><span className="muted small">Aktualisiert</span><strong>{formatDate(repo.pushed_at)}</strong></div>
          <div><span className="muted small">Archiviert</span><strong>{repo.archived ? "Ja" : "Nein"}</strong></div>
        </div>
        <div className="row gap wrap" style={{ marginTop: "0.8rem" }}>
          <a className="btn btn-ghost" href={repo.html_url} target="_blank" rel="noreferrer">GitHub öffnen ↗</a>
          {repo.homepage && <a className="btn btn-ghost" href={repo.homepage} target="_blank" rel="noreferrer">Website ↗</a>}
        </div>
      </Card>
      {(deps.resolved?.length > 0 || deps.manifests?.length > 0) && (
        <Card title="Abhängigkeiten" subtitle={`${deps.resolved?.length || 0} direkte Abhängigkeiten geprüft`}>
          <div className="pill-row">
            <span className="pill">permissiv: {counts.permissive || 0}</span>
            <span className="pill">schwaches Copyleft: {counts.weak || 0}</span>
            <span className="pill">GPL: {counts.strong || 0}</span>
            <span className="pill">AGPL: {counts.agpl || 0}</span>
            <span className="pill">Nicht-OSS: {counts.non_osi || 0}</span>
            <span className="pill">unklar: {counts.unknown || 0}</span>
          </div>
          {deps.resolved?.length > 0 && (
            <div className="table-wrap" style={{ marginTop: "0.8rem" }}>
              <table>
                <thead><tr><th>Paket</th><th>Ökosystem</th><th>Lizenz</th><th>Klasse</th></tr></thead>
                <tbody>
                  {deps.resolved.map((d, i) => (
                    <tr key={i}>
                      <td>{d.name}{d.dev ? <span className="muted small"> (dev)</span> : null}</td>
                      <td>{d.ecosystem}</td>
                      <td>{d.license || "–"}</td>
                      <td><span className={`badge lic-${d.license_class}`}>{d.license_class}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
      {report.website && (
        <Card title="Website-Bezug">
          {report.website.error ? (
            <p className="small muted">{report.website.error}</p>
          ) : (
            <p className="small">
              {report.website.url} – Score {report.website.score ?? "–"}/100 ({report.website.risk_level || "–"}),{" "}
              {report.website.findings} Findings.
            </p>
          )}
        </Card>
      )}
    </>
  );
}

export default function ReportView({ report, onBack, onAsk }) {
  if (!report) return null;
  const markdown = reportToMarkdown(report);
  return (
    <div className="report-view">
      {onBack && (
        <div className="row" style={{ marginBottom: "0.8rem" }}>
          <button className="btn btn-ghost" onClick={onBack}>← Zurück</button>
        </div>
      )}
      <Card>
        <div className="report-head">
          <div>
            <div className="row gap center wrap">
              <h2>{report.kind === "website" ? "Website-Prüfbericht" : "Repository-Prüfbericht"} #{report.id}</h2>
              <RiskBadge level={report.risk_level} />
              {report.kind === "website"
                ? <a className="report-target" href={report.url} target="_blank" rel="noreferrer">{report.target}</a>
                : <span className="report-target">{report.target}</span>}
            </div>
            <p className="muted small">
              {formatDate(report.checked_at || report.created_at)} · {report.method}
            </p>
            {report.summary && <p>{report.summary}</p>}
            {report.disclaimer && <p className="small muted disclaimer">{report.disclaimer}</p>}
          </div>
          <div className="report-score">
            <ScoreRing score={report.score} risk={report.risk_level} />
            <div className="row gap wrap" style={{ justifyContent: "center", marginTop: "0.6rem" }}>
              <CopyButton text={markdown} label="Markdown kopieren" />
              {onAsk && <button className="btn btn-ghost" onClick={() => onAsk(report)}>Im Chat besprechen</button>}
            </div>
          </div>
        </div>
      </Card>

      <Card title={`Findings (${report.findings?.length || 0})`}>
        <FindingsList findings={report.findings || []} />
      </Card>

      {report.kind === "website" && <WebsiteExtras report={report} />}
      {report.kind === "repo" && <RepoExtras report={report} />}
      {report.llm && <LlmBox llm={report.llm} />}
      <p className="small muted foot-note">
        Bericht #{report.id} · JuraValley · Automatisierte Prüfung (Heuristiken), keine Rechtsberatung.
      </p>
    </div>
  );
}
