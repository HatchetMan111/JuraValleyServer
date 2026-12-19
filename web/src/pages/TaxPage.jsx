import React, { useEffect, useState } from "react";
import { getJSON, postJSON, formatEuro } from "../api.js";
import { Button, Card, Field, Notice, Select, Spinner } from "../components/ui.jsx";

const CONTRIB_LABEL = {
  kranken: "Krankenversicherung",
  pflege: "Pflegeversicherung",
  rente: "Rentenversicherung",
  arbeitslosen: "Arbeitslosenversicherung",
};

export default function TaxPage() {
  const [status, setStatus] = useState(null);
  const [form, setForm] = useState({
    year: "2025",
    marital_status: "single",
    gross1: "60000",
    gross2: "0",
    children: "0",
    capital: "0",
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);

  useEffect(() => {
    getJSON("/api/tax/status").then(setStatus).catch((e) => setStatus({ available: false, error: e.message }));
  }, []);

  const set = (key) => (value) => setForm((prev) => ({ ...prev, [key]: value }));

  async function calculate(e) {
    e?.preventDefault();
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const res = await postJSON("/api/tax/calculate", {
        year: Number(form.year),
        marital_status: form.marital_status,
        gross1: Number(form.gross1 || 0),
        gross2: form.marital_status === "married" ? Number(form.gross2 || 0) : 0,
        children: Number(form.children || 0),
        capital: Number(form.capital || 0),
      });
      if (!res.ok) {
        setError(res.error || "Berechnung fehlgeschlagen.");
      } else {
        setResult(res);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function refreshStatus() {
    setStatus(null);
    try {
      setStatus(await postJSON("/api/tax/refresh-status", {}));
    } catch (err) {
      setStatus({ available: false, error: err.message });
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Steuer · GETTSIM</p>
          <h1>Steuer- & Sozialabgaben-Rechner</h1>
          <p className="muted">
            Beispielhaushalt auf Basis des Open-Source-Modells GETTSIM (deutsches Steuer- und Transfersystem,
            entwickelt u. a. von DIW, IZA, ifo, ZEW und IAB). Vereinfachte Beispielrechnung, keine Steuerberatung.
          </p>
        </div>
      </header>

      <Card title="GETTSIM-Status">
        {status === null ? <Spinner /> : (
          <div className="row gap wrap center">
            <span className={`badge ${status.available ? "sev-info" : "sev-high"}`}>
              {status.available ? `bereit${status.version ? ` · v${status.version}` : ""}` : "nicht installiert"}
            </span>
            {!status.available && <span className="small muted">{status.error}</span>}
            <Button variant="ghost" onClick={refreshStatus}>Status neu prüfen</Button>
          </div>
        )}
      </Card>

      <div className="two-col">
        <Card title="Eingaben" subtitle="Bruttojahreseinkommen, Steuerjahr, Familienstand">
          <form onSubmit={calculate} className="form-grid">
            <Field label="Steuerjahr">
              <Select
                value={form.year}
                onChange={set("year")}
                options={["2024", "2025", "2026"].map((y) => ({ value: y, label: y }))}
              />
            </Field>
            <Field label="Familienstand">
              <Select
                value={form.marital_status}
                onChange={set("marital_status")}
                options={[
                  { value: "single", label: "ledig (Einzelveranlagung)" },
                  { value: "married", label: "verheiratet (Zusammenveranlagung)" },
                ]}
              />
            </Field>
            <Field label="Bruttojahreseinkommen Person 1 (€)" hint="Arbeitnehmereinkünfte">
              <input type="text" inputMode="decimal" value={form.gross1} onChange={(e) => set("gross1")(e.target.value)} />
            </Field>
            {form.marital_status === "married" && (
              <Field label="Bruttojahreseinkommen Person 2 (€)">
                <input type="text" inputMode="decimal" value={form.gross2} onChange={(e) => set("gross2")(e.target.value)} />
              </Field>
            )}
            <Field label="Kinder (0–4)">
              <Select
                value={form.children}
                onChange={set("children")}
                options={["0", "1", "2", "3", "4"].map((n) => ({ value: n, label: n }))}
              />
            </Field>
            <Field label="Kapitalerträge pro Jahr (€, optional)" hint="werden pauschal besteuert (Abgeltungsteuer)">
              <input type="text" inputMode="decimal" value={form.capital} onChange={(e) => set("capital")(e.target.value)} />
            </Field>
            <div className="row gap wrap">
              <Button type="submit" disabled={busy || status?.available === false}>{busy ? "Berechne …" : "Berechnen"}</Button>
              {busy && <Spinner label="GETTSIM rechnet (dauert ca. 5–10 s) …" />}
            </div>
          </form>
          {error && <Notice kind="error">{error}</Notice>}
        </Card>

        <Card title="Ergebnis" subtitle="Jahresbeträge (gerundet)">
          {!result && !busy && (
            <p className="muted small">
              Noch keine Berechnung. Annahmen: Alleinerziehende/verheiratete Angestellte, Alter 35, kinderlos oder
              mit Kindern (10 Jahre), gesetzliche Krankenversicherung.
            </p>
          )}
          {result && (
            <div className="tax-result">
              <div className="result-banner ok" style={{ marginBottom: "1rem" }}>
                <strong>{formatEuro(result.net)} netto / Jahr</strong>
                <span>{formatEuro(result.monthly_net)} pro Monat · Brutto {formatEuro(result.gross)}</span>
              </div>
              <div className="kv-grid">
                <div><span className="muted small">Einkommensteuer inkl. Soli</span><strong>{formatEuro(result.income_tax)}</strong></div>
                <div><span className="muted small">Sozialabgaben (Arbeitnehmer)</span><strong>{formatEuro(result.social_total)}</strong></div>
                <div><span className="muted small">Netto monatlich</span><strong>{formatEuro(result.monthly_net)}</strong></div>
                <div><span className="muted small">Steuer monatlich</span><strong>{formatEuro(result.monthly_income_tax)}</strong></div>
              </div>
              <h4 style={{ marginTop: "1rem" }}>Sozialversicherung im Detail</h4>
              <div className="table-wrap">
                <table>
                  <thead><tr><th>Beitrag</th><th>Arbeitnehmeranteil / Jahr</th></tr></thead>
                  <tbody>
                    {Object.entries(result.contributions || {}).map(([key, value]) => (
                      <tr key={key}><td>{CONTRIB_LABEL[key] || key}</td><td>{formatEuro(value)}</td></tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="small muted" style={{ marginTop: "0.8rem" }}>
                Berechnung für Steuerjahr {result.year}, {result.marital_status === "married" ? "verheiratet" : "ledig"},
                {" "}{result.children} Kind(er). {result.solidarity_surcharge_included ? "Soli ist in der Einkommensteuer enthalten. " : ""}
                Vereinfachtes Modell ohne individuelle Werbungskosten, Sonderausgaben oder Kinderzuschläge.
              </p>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
