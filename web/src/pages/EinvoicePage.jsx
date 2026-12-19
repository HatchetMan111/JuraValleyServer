import React, { useEffect, useRef, useState } from "react";
import { api, getJSON } from "../api.js";
import { Button, Card, Notice, Spinner } from "../components/ui.jsx";

export default function EinvoicePage() {
  const [status, setStatus] = useState(null);
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);
  const inputRef = useRef(null);

  useEffect(() => {
    getJSON("/api/einvoice/status").then(setStatus).catch((e) => setError(e.message));
  }, []);

  function onPick(ev) {
    const selected = ev.target.files?.[0];
    if (selected) {
      setFile(selected);
      setResult(null);
      setError("");
    }
  }

  async function validate() {
    if (!file) return;
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const form = new FormData();
      form.append("file", file, file.name);
      const res = await api("/api/einvoice/validate", { method: "POST", body: form, isForm: true });
      setResult(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  function reset() {
    setFile(null);
    setResult(null);
    setError("");
    if (inputRef.current) inputRef.current.value = "";
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">E-Rechnung · KoSIT-Validator</p>
          <h1>XRechnung / ZUGFeRD prüfen</h1>
          <p className="muted">
            Amtlicher KoSIT-Validator mit XRechnung-3.0.2-Konfiguration (EN 16931). Prüft XML-Rechnungen
            (UBL/CII) und PDFs mit eingebettetem ZUGFeRD-/Factur-X-XML.
          </p>
        </div>
      </header>

      {error && <Notice kind="error">{error}</Notice>}

      <Card title="Validator-Status">
        {!status ? <Spinner /> : (
          <div className="row gap wrap center">
            <span className={`badge ${status.ready ? "sev-info" : "sev-high"}`}>
              {status.ready ? "Bereit" : "Nicht verfügbar"}
            </span>
            {status.jar && <span className="small muted">{status.jar.split("/").pop()}</span>}
            {!status.ready && <span className="small muted">{status.error}</span>}
          </div>
        )}
      </Card>

      <Card title="Rechnung hochladen" subtitle="Datei hier ablegen oder auswählen (XML oder PDF mit eingebettetem XML, max. 15 MB)">
        <div
          className="dropzone"
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            const dropped = e.dataTransfer.files?.[0];
            if (dropped) {
              setFile(dropped);
              setResult(null);
              setError("");
            }
          }}
          onClick={() => inputRef.current?.click()}
        >
          <input ref={inputRef} type="file" accept=".xml,.pdf,text/xml,application/pdf" onChange={onPick} hidden />
          {file ? (
            <div>
              <strong>{file.name}</strong>
              <p className="small muted">{(file.size / 1024).toFixed(1)} KB · klicken zum Wechseln</p>
            </div>
          ) : (
            <div>
              <strong>Datei auswählen oder hierher ziehen</strong>
              <p className="small muted">XML-Rechnung (XRechnung), ZUGFeRD/Factur-X-PDF</p>
            </div>
          )}
        </div>
        <div className="row gap wrap" style={{ marginTop: "0.8rem" }}>
          <Button onClick={validate} disabled={!file || busy || status?.ready === false}>
            {busy ? "Prüfe …" : "Rechnung prüfen"}
          </Button>
          <Button variant="ghost" onClick={reset} disabled={busy}>Zurücksetzen</Button>
          {busy && <Spinner label="KoSIT-Validator läuft …" />}
        </div>
      </Card>

      {result && (
        <>
          <div className={`result-banner ${result.valid ? "ok" : "bad"}`}>
            <strong>{result.valid ? "Rechnung ist gültig ✓" : "Rechnung ist ungültig ✗"}</strong>
            <span>{result.filename} · {result.scenario || "Szenario unbekannt"} · {result.engine || "KoSIT"}</span>
          </div>

          <div className="two-col">
            <Card title={`Fehler (${result.errors?.length || 0})`}>
              {result.errors?.length ? (
                <ul className="msg-list">
                  {result.errors.map((m, i) => (
                    <li key={i} className="sev-border-high">
                      <span className="badge sev-high">{m.level}</span> {m.code && <code>{m.code}</code>}
                      <p className="small">{m.text}</p>
                      {m.xpath && <p className="small muted mono">{m.xpath}</p>}
                    </li>
                  ))}
                </ul>
              ) : <p className="muted small">Keine Fehler.</p>}
            </Card>
            <Card title={`Warnungen & Hinweise (${(result.warnings?.length || 0) + (result.infos?.length || 0)})`}>
              {(result.warnings?.length || 0) + (result.infos?.length || 0) === 0 ? (
                <p className="muted small">Keine Warnungen oder Hinweise.</p>
              ) : (
                <ul className="msg-list">
                  {(result.warnings || []).map((m, i) => (
                    <li key={`w${i}`} className="sev-border-medium">
                      <span className="badge sev-medium">{m.level}</span> {m.code && <code>{m.code}</code>}
                      <p className="small">{m.text}</p>
                    </li>
                  ))}
                  {(result.infos || []).map((m, i) => (
                    <li key={`i${i}`} className="sev-border-info">
                      <span className="badge sev-info">{m.level}</span> {m.code && <code>{m.code}</code>}
                      <p className="small">{m.text}</p>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>

          <Card title="Prüfschritte">
            <div className="pill-row">
              {(result.steps || []).map((s, i) => (
                <span key={i} className={`pill ${s.valid ? "pill-ok" : "pill-bad"}`}>
                  {s.valid ? "✓" : "✗"} {s.id} {s.messages ? `(${s.messages})` : ""}
                </span>
              ))}
            </div>
            {result.html_url && (
              <div style={{ marginTop: "1rem" }}>
                <h4>KoSIT-Prüfbericht (HTML)</h4>
                <iframe
                  className="report-frame"
                  title="KoSIT-Prüfbericht"
                  sandbox=""
                  src={result.html_url}
                />
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
