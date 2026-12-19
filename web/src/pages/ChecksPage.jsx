import React, { useEffect, useState } from "react";
import { postJSON } from "../api.js";
import { Button, Card, Field, Notice, Select, Spinner, Tabs } from "../components/ui.jsx";
import ReportView from "../components/ReportView.jsx";

function WebsiteForm({ onResult, onAsk }) {
  const [url, setUrl] = useState("");
  const [maxPages, setMaxPages] = useState("6");
  const [useLlm, setUseLlm] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [report, setReport] = useState(null);

  async function submit(e) {
    e.preventDefault();
    if (!url.trim()) return;
    setBusy(true);
    setError("");
    setReport(null);
    try {
      const res = await postJSON("/api/checks/website", {
        url: url.trim(),
        max_pages: Number(maxPages),
        use_llm: useLlm,
      });
      setReport(res);
      onResult?.(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  if (report) {
    return (
      <ReportView report={report} onBack={() => setReport(null)} onAsk={onAsk} />
    );
  }

  return (
    <Card title="Website prüfen" subtitle="Statische Analyse: Impressum, Datenschutzerklärung, Tracker, Cookies, HTTPS, AGB/Widerruf (Shop-Indiz)">
      <form onSubmit={submit} className="form-grid">
        <Field label="Website-URL">
          <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://example.de" />
        </Field>
        <div className="form-row">
          <Field label="Seiten crawlen">
            <Select
              value={maxPages}
              onChange={setMaxPages}
              options={[3, 4, 6, 8, 10, 12].map((n) => ({ value: String(n), label: `${n} Seiten` }))}
            />
          </Field>
          <label className="checkbox-field">
            <input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} />
            <span>KI-Bewertung (OpenRouter/Ollama, falls konfiguriert)</span>
          </label>
        </div>
        <div className="row gap wrap">
          <Button type="submit" disabled={busy || !url.trim()}>{busy ? "Prüfe Website …" : "Website prüfen"}</Button>
          {busy && <Spinner label="Crawle Seiten und werte aus …" />}
        </div>
      </form>
      {error && <Notice kind="error">{error}</Notice>}
      <p className="small muted">
        Hinweis: Die Prüfung ist statisch (kein JavaScript-Rendering) und nutzt Heuristiken. Sie ersetzt keine
        anwaltliche Prüfung; Impressumspflichten ergeben sich aus § 5 DDG, Datenschutz aus Art. 13 DSGVO / § 25 TDDDG.
      </p>
    </Card>
  );
}

function RepoForm({ onAsk }) {
  const [repo, setRepo] = useState("");
  const [includeWebsite, setIncludeWebsite] = useState(true);
  const [useLlm, setUseLlm] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [report, setReport] = useState(null);

  async function submit(e) {
    e.preventDefault();
    if (!repo.trim()) return;
    setBusy(true);
    setError("");
    setReport(null);
    try {
      const res = await postJSON("/api/checks/repo", {
        repo: repo.trim(),
        include_website: includeWebsite,
        use_llm: useLlm,
      });
      setReport(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  if (report) {
    return <ReportView report={report} onBack={() => setReport(null)} onAsk={onAsk} />;
  }

  return (
    <Card title="GitHub-Repository prüfen" subtitle="Lizenz, Copyleft-Pflichten, Abhängigkeitslizenzen, Secret-Muster, Dateien und Website-Bezug">
      <form onSubmit={submit} className="form-grid">
        <Field label="Repository" hint="owner/repo oder vollständige GitHub-URL (öffentliche Repos)">
          <input value={repo} onChange={(e) => setRepo(e.target.value)} placeholder="z. B. Speicherstadt/haben" />
        </Field>
        <div className="form-row">
          <label className="checkbox-field">
            <input type="checkbox" checked={includeWebsite} onChange={(e) => setIncludeWebsite(e.target.checked)} />
            <span>Homepage mitprüfen</span>
          </label>
          <label className="checkbox-field">
            <input type="checkbox" checked={useLlm} onChange={(e) => setUseLlm(e.target.checked)} />
            <span>KI-Bewertung (OpenRouter/Ollama)</span>
          </label>
        </div>
        <div className="row gap wrap">
          <Button type="submit" disabled={busy || !repo.trim()}>{busy ? "Prüfe Repository …" : "Repository prüfen"}</Button>
          {busy && <Spinner label="Lade Metadaten, Lizenzen und Abhängigkeiten …" />}
        </div>
      </form>
      {error && <Notice kind="error">{error}</Notice>}
      <p className="small muted">
        Lizenzdaten kommen von GitHub und den Paket-Registries (npm, PyPI, crates.io, Packagist). Für private Repos
        oder höhere GitHub-Limits kann in den Einstellungen ein GitHub-Token hinterlegt werden.
      </p>
    </Card>
  );
}

export default function ChecksPage({ navigate, params }) {
  const [tab, setTab] = useState(params?.tab || "website");
  useEffect(() => { if (params?.tab) setTab(params.tab); }, [params?.tab]);
  const ask = (report) => navigate("chat", {
    prefill: `Fasse den Prüfbericht #${report.id} (${report.target}) zusammen und gib konkrete Empfehlungen.`,
  });

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Rechtliche Vorprüfung</p>
          <h1>Website- & Repository-Check</h1>
          <p className="muted">Automatisierte Prüfung auf typische rechtliche Auffälligkeiten – mit Quellen, Score und optionaler KI-Einschätzung.</p>
        </div>
      </header>
      <Tabs
        active={tab}
        onChange={setTab}
        tabs={[
          { id: "website", label: "Website prüfen" },
          { id: "repo", label: "GitHub-Repo prüfen" },
        ]}
      />
      {tab === "website" && <WebsiteForm onAsk={ask} />}
      {tab === "repo" && <RepoForm onAsk={ask} />}
    </div>
  );
}
