import React, { useEffect, useState } from "react";
import { getJSON, postJSON, formatNumber } from "../api.js";
import { Button, Card, Empty, Field, Modal, Notice, Select, Spinner, Tabs } from "../components/ui.jsx";

const JURISDICTIONS = [
  "", "ordentliche Gerichtsbarkeit", "Arbeitsgerichtsbarkeit", "Verwaltungsgerichtsbarkeit",
  "Sozialgerichtsbarkeit", "Finanzgerichtsbarkeit", "Verfassungsgerichtsbarkeit",
];
const DECISION_TYPES = ["", "Urteil", "Beschluss", "Vorlagebeschluss", "Schlussantrag des Generalanwalts"];

function CaseDetailModal({ caseId, onClose, onAsk }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    getJSON(`/api/legal/cases/${caseId}`)
      .then((d) => active && setData(d))
      .catch((e) => active && setError(e.message));
    return () => { active = false; };
  }, [caseId]);
  const citation = data
    ? [data.court, data.date, data.file_number, data.ecli].filter(Boolean).join(", ")
    : "";
  return (
    <Modal
      title={data ? `${data.court || "Entscheidung"} – ${data.date || ""}` : "Entscheidung"}
      onClose={onClose}
      footer={data && (
        <div className="row gap wrap">
          <Button variant="ghost" onClick={() => navigator.clipboard?.writeText(citation)}>Zitat kopieren</Button>
          <Button onClick={() => { onClose(); onAsk(`Fasse diese Entscheidung zusammen und erkläre die Kernaussage: ${citation}\n\n${data.content_text.slice(0, 4000)}`); }}>
            Im Chat besprechen
          </Button>
        </div>
      )}
    >
      {error && <Notice kind="error">{error}</Notice>}
      {!data && !error && <Spinner />}
      {data && (
        <div className="detail-view">
          <div className="kv-grid">
            <div><span className="muted small">Gericht</span><strong>{data.court || "–"}</strong></div>
            <div><span className="muted small">Datum</span><strong>{data.date || "–"}</strong></div>
            <div><span className="muted small">Aktenzeichen</span><strong>{data.file_number || "–"}</strong></div>
            <div><span className="muted small">Typ</span><strong>{data.type || "–"}</strong></div>
            <div><span className="muted small">ECLI</span><strong>{data.ecli || "–"}</strong></div>
            <div><span className="muted small">Umfang</span><strong>{formatNumber(data.content_length)} Zeichen</strong></div>
          </div>
          <pre className="law-text">{data.content_text}</pre>
        </div>
      )}
    </Modal>
  );
}

function LawDetailModal({ lawId, onClose, onAsk }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    getJSON(`/api/legal/laws/${lawId}`)
      .then((d) => active && setData(d))
      .catch((e) => active && setError(e.message));
    return () => { active = false; };
  }, [lawId]);
  return (
    <Modal
      title={data ? `${data.book_code || ""} ${data.section || ""} – ${data.title || ""}` : "Gesetz"}
      onClose={onClose}
      footer={data && (
        <Button onClick={() => { onClose(); onAsk(`Erkläre mir ${data.book_code || ""} ${data.section || ""}: ${data.title || ""}\n\n${data.content_text.slice(0, 4000)}`); }}>
          Im Chat besprechen
        </Button>
      )}
    >
      {error && <Notice kind="error">{error}</Notice>}
      {!data && !error && <Spinner />}
      {data && <pre className="law-text">{data.content_text}</pre>}
    </Modal>
  );
}

function CasesTab({ onAsk }) {
  const [q, setQ] = useState("");
  const [book, setBook] = useState("");
  const [section, setSection] = useState("");
  const [jurisdiction, setJurisdiction] = useState("");
  const [decisionType, setDecisionType] = useState("");
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [openCase, setOpenCase] = useState(null);

  async function search(e) {
    e?.preventDefault();
    if (!q.trim()) return;
    setLoading(true);
    setError("");
    try {
      const params = new URLSearchParams({ q: q.trim(), page_size: "10" });
      if (book.trim()) params.set("cited_law_book", book.trim());
      if (section.trim()) params.set("cited_law_section", section.trim());
      if (jurisdiction) params.set("court_jurisdiction", jurisdiction);
      if (decisionType) params.set("decision_type", decisionType);
      setData(await getJSON(`/api/legal/cases/search?${params.toString()}`));
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div>
      <form className="search-form" onSubmit={search}>
        <div className="search-row">
          <Field label="Volltextsuche in Urteilen">
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="z. B. Mietminderung, Schimmel, Werkvertrag …" />
          </Field>
          <Button type="submit" disabled={loading || !q.trim()}>{loading ? "Suche …" : "Suchen"}</Button>
        </div>
        <details className="filters">
          <summary>Filter (Rechtsgebiet, Zitat, Zeitraum)</summary>
          <div className="filter-grid">
            <Field label="Zitiertes Gesetz (Code)">
              <input value={book} onChange={(e) => setBook(e.target.value)} placeholder="bgb" />
            </Field>
            <Field label="Paragraph/Artikel">
              <input value={section} onChange={(e) => setSection(e.target.value)} placeholder="823" />
            </Field>
            <Field label="Gerichtsbarkeit">
              <Select value={jurisdiction} onChange={setJurisdiction} options={JURISDICTIONS.map((j) => ({ value: j, label: j || "alle" }))} />
            </Field>
            <Field label="Entscheidungsart">
              <Select value={decisionType} onChange={setDecisionType} options={DECISION_TYPES.map((d) => ({ value: d, label: d || "alle" }))} />
            </Field>
          </div>
        </details>
      </form>
      {error && <Notice kind="error">{error}</Notice>}
      {data && (
        <>
          <p className="muted small result-meta">{formatNumber(data.count)} Treffer (Top {data.results.length} angezeigt) · Quelle: Open Legal Data</p>
          {data.results.length === 0 ? <Empty>Keine Entscheidungen gefunden.</Empty> : (
            <ul className="result-list">
              {data.results.map((r) => (
                <li key={r.id} className="result-item">
                  <button type="button" className="result-main" onClick={() => setOpenCase(r.id)}>
                    <div className="row space-between wrap gap">
                      <strong>{r.court || r.court_jurisdiction || "Gericht"} · {r.date || "–"}</strong>
                      <span className="small muted">{r.decision_type || ""} {r.court_level_of_appeal ? `· ${r.court_level_of_appeal}` : ""}</span>
                    </div>
                    {r.snippets?.map((s, i) => <p key={i} className="snippet">{s}</p>)}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {!data && !loading && !error && (
        <Empty>Stichwort eingeben und suchen. Die Datenbank enthält über 400.000 Gerichtsentscheidungen (Open Legal Data).</Empty>
      )}
      {openCase && <CaseDetailModal caseId={openCase} onClose={() => setOpenCase(null)} onAsk={onAsk} />}
    </div>
  );
}

function LawsSearchTab({ onAsk }) {
  const [q, setQ] = useState("");
  const [book, setBook] = useState("");
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [openLaw, setOpenLaw] = useState(null);

  async function search(e) {
    e?.preventDefault();
    if (!q.trim()) return;
    setLoading(true);
    setError("");
    try {
      const params = new URLSearchParams({ q: q.trim(), page_size: "10" });
      if (book.trim()) params.set("book_code", book.trim());
      setData(await getJSON(`/api/legal/laws/search?${params.toString()}`));
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div>
      <form className="search-form" onSubmit={search}>
        <div className="search-row">
          <Field label="Volltextsuche in Gesetzesabschnitten">
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="z. B. Mietminderung, Gewährleistung, Kündigung" />
          </Field>
          <Field label="Gesetz (optional)" className="narrow">
            <input value={book} onChange={(e) => setBook(e.target.value)} placeholder="BGB" />
          </Field>
          <Button type="submit" disabled={loading || !q.trim()}>{loading ? "Suche …" : "Suchen"}</Button>
        </div>
      </form>
      {error && <Notice kind="error">{error}</Notice>}
      {data && (
        <>
          <p className="muted small result-meta">{formatNumber(data.count)} Treffer (Top {data.results.length}) · Quelle: Open Legal Data</p>
          {data.results.length === 0 ? <Empty>Keine Gesetzesabschnitte gefunden.</Empty> : (
            <ul className="result-list">
              {data.results.map((r) => (
                <li key={r.id} className="result-item">
                  <button type="button" className="result-main" onClick={() => setOpenLaw(r.id)}>
                    <div className="row space-between wrap gap">
                      <strong>{r.book_code} · {r.title}</strong>
                    </div>
                    {r.snippets?.map((s, i) => <p key={i} className="snippet">{s}</p>)}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {!data && !loading && !error && <Empty>Gesetzesabschnitte durchsuchen oder im Tab „Amtliche Gesetze“ ganze Gesetze lesen.</Empty>}
      {openLaw && <LawDetailModal lawId={openLaw} onClose={() => setOpenLaw(null)} onAsk={onAsk} />}
    </div>
  );
}

function TocTab({ onAsk }) {
  const [q, setQ] = useState("");
  const [toc, setToc] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [law, setLaw] = useState(null);
  const [lawLoading, setLawLoading] = useState(false);
  const [sectionFilter, setSectionFilter] = useState("");

  async function loadToc(query = q) {
    setLoading(true);
    setError("");
    try {
      const params = new URLSearchParams({ limit: "80" });
      if (query.trim()) params.set("q", query.trim());
      setToc(await getJSON(`/api/legal/toc?${params.toString()}`));
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { loadToc(""); }, []);

  async function refresh() {
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const res = await postJSON("/api/legal/toc/refresh", {});
      setNotice(`Inhaltsverzeichnis aktualisiert: ${formatNumber(res.count)} Gesetze.`);
      await loadToc("");
    } catch (err) {
      setError(err.message);
      setLoading(false);
    }
  }

  async function openLaw(slug, force = false) {
    setLawLoading(true);
    setError("");
    setSectionFilter("");
    try {
      setLaw(await getJSON(`/api/legal/toc/${encodeURIComponent(slug)}${force ? "?force=1" : ""}`));
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (err) {
      setError(err.message);
    } finally {
      setLawLoading(false);
    }
  }

  if (law) {
    const sections = (law.sections || []).filter((s) =>
      !sectionFilter.trim() ||
      `${s.label} ${s.title} ${s.text.slice(0, 400)}`.toLowerCase().includes(sectionFilter.toLowerCase())
    );
    return (
      <div>
        <div className="row gap wrap" style={{ marginBottom: "0.8rem" }}>
          <Button variant="ghost" onClick={() => setLaw(null)}>← Zur Gesetzesliste</Button>
          <Button variant="ghost" onClick={() => openLaw(law.slug, true)}>Vom Server neu laden</Button>
          <Button onClick={() => onAsk(`Erkläre mir das Gesetz ${law.title} (${law.short || law.slug}) in Grundzügen und nenne die wichtigsten Paragrafen.`)}>Im Chat fragen</Button>
          <a className="btn btn-ghost" href={law.source_url} target="_blank" rel="noreferrer">Quelle: gesetze-im-internet.de ↗</a>
        </div>
        {error && <Notice kind="error">{error}</Notice>}
        <Card title={law.title} subtitle={`${law.short || ""} · Stand: ${law.stand || "–"} · ${law.section_count} Abschnitte`}>
          <input
            value={sectionFilter}
            onChange={(e) => setSectionFilter(e.target.value)}
            placeholder="Abschnitte filtern (z. B. § 823 oder Schadensersatz) …"
            style={{ marginBottom: "0.8rem" }}
          />
          {sections.length === 0 ? <Empty>Keine Abschnitte gefunden.</Empty> : (
            <div className="law-sections">
              {sections.map((s, i) => (
                <details key={i} className="law-section" open={sections.length <= 3}>
                  <summary><strong>{s.label || "—"}</strong> {s.title || ""}</summary>
                  <pre className="law-text">{s.text}</pre>
                </details>
              ))}
            </div>
          )}
        </Card>
      </div>
    );
  }

  return (
    <div>
      <form className="search-form" onSubmit={(e) => { e.preventDefault(); loadToc(); }}>
        <div className="search-row">
          <Field label="Amtliche Gesetze (gesetze-im-internet.de) – Titel oder Abkürzung">
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="z. B. BGB, StGB, Grundgesetz, Handelsgesetzbuch" />
          </Field>
          <Button type="submit" disabled={loading}>{loading ? "Lade …" : "Suchen"}</Button>
          <Button variant="ghost" onClick={refresh} disabled={loading}>Inhaltsverzeichnis aktualisieren</Button>
        </div>
      </form>
      {notice && <Notice kind="ok">{notice}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}
      {lawLoading && <Spinner label="Gesetz wird geladen …" />}
      {toc && (
        <>
          <p className="muted small result-meta">{toc.count ? `${formatNumber(toc.count)} Gesetze im Verzeichnis` : "Verzeichnis leer – aktualisieren"}{toc.results.length ? ` · ${toc.results.length} angezeigt` : ""}</p>
          {toc.results.length === 0 ? <Empty>Keine Gesetze gefunden. Ggf. „Inhaltsverzeichnis aktualisieren“ klicken.</Empty> : (
            <ul className="toc-list">
              {toc.results.map((item) => (
                <li key={item.slug}>
                  <button type="button" className="toc-item" onClick={() => openLaw(item.slug)}>
                    <strong>{item.title}</strong>
                    <span className="muted small">{item.slug}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {loading && <Spinner label="Lade Gesetzesverzeichnis …" />}
    </div>
  );
}

function CitationTab() {
  const [citation, setCitation] = useState("");
  const [type, setType] = useState("");
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function check(e) {
    e?.preventDefault();
    if (!citation.trim()) return;
    setLoading(true);
    setError("");
    try {
      const params = new URLSearchParams({ citation: citation.trim() });
      if (type) params.set("type", type);
      setResult(await getJSON(`/api/legal/citations/validate?${params.toString()}`));
    } catch (err) {
      setError(err.message);
      setResult(null);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div>
      <Card title="Rechtszitat prüfen" subtitle="Prüft, ob ein Zitat in der Open-Legal-Data-Datenbank auffindbar ist (z. B. „§ 823 BGB“, „BGB § 536“).">
        <form className="search-form" onSubmit={check}>
          <div className="search-row">
            <Field label="Zitat">
              <input value={citation} onChange={(e) => setCitation(e.target.value)} placeholder="§ 823 BGB" />
            </Field>
            <Field label="Typ" className="narrow">
              <Select
                value={type}
                onChange={setType}
                options={[
                  { value: "", label: "automatisch" },
                  { value: "law", label: "Gesetz" },
                  { value: "case", label: "Entscheidung" },
                ]}
              />
            </Field>
            <Button type="submit" disabled={loading || !citation.trim()}>{loading ? "Prüfe …" : "Prüfen"}</Button>
          </div>
        </form>
        {error && <Notice kind="error">{error}</Notice>}
        {result && (
          <div className="citation-result">
            <Notice kind={result.found ? "ok" : "warn"}>
              {result.found ? "Zitat in der Datenbank gefunden." : "Kein Treffer für dieses Zitat."}
              {result.message && ` – ${result.message}`}
            </Notice>
            {result.type && <p className="small muted">Erkannter Typ: {result.type}</p>}
            {result.matches?.length > 0 && (
              <ul className="result-list">
                {result.matches.map((m, i) => (
                  <li key={i} className="result-item static">
                    <strong>{m.book_code} {m.section} {m.title ? `– ${m.title}` : ""}</strong>
                    <span className="small muted"> ID {m.id}</span>
                  </li>
                ))}
              </ul>
            )}
            {result.input_type_mismatch?.message && <p className="small muted">{result.input_type_mismatch.message}</p>}
          </div>
        )}
      </Card>
    </div>
  );
}

export default function LegalPage({ navigate, params }) {
  const [tab, setTab] = useState(params?.tab || "cases");
  useEffect(() => { if (params?.tab) setTab(params.tab); }, [params?.tab]);
  const ask = (prefill) => navigate("chat", { prefill });
  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Rechtsdatenbanken</p>
          <h1>Gesetze & Urteile</h1>
          <p className="muted">Open Legal Data (REST-API, kostenlos) + amtliche Gesetze von gesetze-im-internet.de. Anonymes Limit: 100 Anfragen/Tag – ein kostenloses API-Token in den Einstellungen erhöht auf 1.000/Stunde.</p>
        </div>
      </header>
      <Tabs
        active={tab}
        onChange={setTab}
        tabs={[
          { id: "cases", label: "Urteile" },
          { id: "laws", label: "Gesetzessuche" },
          { id: "toc", label: "Amtliche Gesetze" },
          { id: "citation", label: "Zitat prüfen" },
        ]}
      />
      <Card>
        {tab === "cases" && <CasesTab onAsk={ask} />}
        {tab === "laws" && <LawsSearchTab onAsk={ask} />}
        {tab === "toc" && <TocTab onAsk={ask} />}
        {tab === "citation" && <CitationTab />}
      </Card>
    </div>
  );
}
