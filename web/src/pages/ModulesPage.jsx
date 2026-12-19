import React, { useEffect, useRef, useState } from "react";
import { getJSON, postJSON, putJSON } from "../api.js";
import { Button, Card, Field, Modal, Notice, Spinner } from "../components/ui.jsx";
import { moduleStatusMeta } from "./DashboardPage.jsx";

export default function ModulesPage() {
  const [modules, setModules] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [installTarget, setInstallTarget] = useState(null);
  const [domain, setDomain] = useState("");
  const [busyId, setBusyId] = useState("");
  const [logs, setLogs] = useState(null);
  const [externalTarget, setExternalTarget] = useState(null);
  const [externalUrl, setExternalUrl] = useState("");
  const pollRef = useRef(null);

  async function load(silent = false) {
    if (!silent) setLoading(true);
    try {
      const res = await getJSON("/api/modules");
      setModules(res.modules || []);
      setError("");
    } catch (err) {
      setError(err.message);
    } finally {
      if (!silent) setLoading(false);
    }
  }

  useEffect(() => {
    load();
    return () => clearInterval(pollRef.current);
  }, []);

  useEffect(() => {
    clearInterval(pollRef.current);
    if (modules.some((m) => m.status === "installing")) {
      pollRef.current = setInterval(() => load(true), 3000);
    }
    return () => clearInterval(pollRef.current);
  }, [modules]);

  async function openInstall(mod) {
    setDomain("");
    setInstallTarget(mod);
  }

  async function submitInstall() {
    const mod = installTarget;
    if (!mod) return;
    setBusyId(mod.id);
    setNotice("");
    setError("");
    try {
      const cfg = {};
      if (mod.requires?.domain) cfg.domain = domain.trim();
      await postJSON(`/api/modules/${mod.id}/install`, { config: cfg });
      setInstallTarget(null);
      setNotice(`${mod.name}: Installation gestartet. Das kann einige Minuten dauern (Image-Pull).`);
      await load(true);
    } catch (err) {
      setError(err.message);
      setInstallTarget(null);
    } finally {
      setBusyId("");
    }
  }

  async function action(mod, act) {
    if (act === "uninstall" && !window.confirm(`${mod.name}-Container entfernen? Datenbände bleiben erhalten.`)) return;
    setBusyId(mod.id);
    setNotice("");
    setError("");
    try {
      await postJSON(`/api/modules/${mod.id}/${act}`, {});
      setNotice(`${mod.name}: ${act} ausgeführt.`);
      await load(true);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyId("");
    }
  }

  async function showLogs(mod) {
    setLogs({ name: mod.name, text: "Lade Logs …" });
    try {
      const res = await fetch(`/api/modules/${mod.id}/logs`);
      const text = await res.text();
      setLogs({ name: mod.name, text });
    } catch (err) {
      setLogs({ name: mod.name, text: `Fehler: ${err.message}` });
    }
  }

  async function openExternal(mod) {
    setExternalUrl(mod.external_url || "");
    setExternalTarget(mod);
  }

  async function saveExternal(clear = false) {
    if (!externalTarget) return;
    try {
      await putJSON(`/api/modules/${externalTarget.id}/external`, { url: clear ? "" : externalUrl.trim() });
      setExternalTarget(null);
      setNotice("Externe URL gespeichert.");
      await load(true);
    } catch (err) {
      setError(err.message);
      setExternalTarget(null);
    }
  }

  if (loading) return <div className="page"><Spinner label="Module werden geladen …" /></div>;

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Projekte · Docker</p>
          <h1>Module</h1>
          <p className="muted">
            Weitere Open-Source-Projekte aus der Recherche – per Docker im selben Container nachinstallierbar oder
            als externe Instanz verknüpft. Läuft im LAN ohne Login-Schutz; nur intern betreiben.
          </p>
        </div>
        <Button variant="ghost" onClick={() => load()}>Aktualisieren</Button>
      </header>
      {error && <Notice kind="error">{error}</Notice>}
      {notice && <Notice kind="ok">{notice}</Notice>}

      <div className="module-grid">
        {modules.map((mod) => {
          const meta = moduleStatusMeta(mod.status);
          const busy = busyId === mod.id || mod.status === "installing";
          return (
            <Card key={mod.id} className="module-card">
              <div className="row space-between wrap gap">
                <div>
                  <div className="row gap center wrap">
                    <h3>{mod.name}</h3>
                    <span className={`badge tone-${meta.tone}`}>{meta.label}</span>
                    {mod.experimental && <span className="badge sev-medium">experimentell</span>}
                  </div>
                  <p className="small muted">{mod.category} · {mod.resource_hint}</p>
                </div>
              </div>
              <p className="small">{mod.description}</p>
              {mod.message && <p className="small muted module-msg">{mod.message}</p>}
              {mod.url && (
                <p className="small"><a href={mod.url} target="_blank" rel="noreferrer">{mod.url} ↗</a></p>
              )}
              {mod.status === "installing" && <Spinner label="Installation läuft (Image-Pull/Start) …" />}

              <div className="row gap wrap module-actions">
                {mod.status === "running" && mod.url && (
                  <a className="btn btn-primary" href={mod.url} target="_blank" rel="noreferrer">Öffnen ↗</a>
                )}
                {mod.status === "external" && mod.url && (
                  <a className="btn btn-primary" href={mod.url} target="_blank" rel="noreferrer">Extern öffnen ↗</a>
                )}
                {mod.installable && ["not_installed", "stopped", "error", "unavailable"].includes(mod.status) && (
                  <Button onClick={() => openInstall(mod)} disabled={busy || !mod.docker_available && mod.status !== "error"}>
                    Installieren
                  </Button>
                )}
                {mod.installable && mod.status === "running" && (
                  <>
                    <Button variant="ghost" onClick={() => action(mod, "stop")} disabled={busy}>Stoppen</Button>
                    <Button variant="ghost" onClick={() => action(mod, "restart")} disabled={busy}>Neustart</Button>
                  </>
                )}
                {mod.installable && ["stopped", "error"].includes(mod.status) && (
                  <Button variant="ghost" onClick={() => action(mod, "start")} disabled={busy}>Starten</Button>
                )}
                {mod.installable && ["running", "stopped", "error"].includes(mod.status) && (
                  <Button variant="ghost" onClick={() => action(mod, "uninstall")} disabled={busy}>Entfernen</Button>
                )}
                <Button variant="ghost" onClick={() => showLogs(mod)}>Logs</Button>
                <Button variant="ghost" onClick={() => openExternal(mod)}>
                  {mod.external_url ? "Extern-URL ändern" : "Extern-URL"}
                </Button>
                <a className="btn btn-ghost" href={mod.guide} target="_blank" rel="noreferrer">Upstream ↗</a>
              </div>
              {!mod.docker_available && mod.installable && (
                <p className="small muted">Docker ist im Container nicht verfügbar – lokale Module können nicht installiert werden.</p>
              )}
            </Card>
          );
        })}
      </div>

      {installTarget && (
        <Modal
          title={`${installTarget.name} installieren`}
          onClose={() => setInstallTarget(null)}
          footer={(
            <>
              <Button variant="ghost" onClick={() => setInstallTarget(null)}>Abbrechen</Button>
              <Button onClick={submitInstall} disabled={!!busyId}>Installation starten</Button>
            </>
          )}
        >
          <p className="small">{installTarget.description}</p>
          {installTarget.requires?.domain && (
            <Field
              label={installTarget.requires.domain.label}
              hint="Die Domain muss auf diesen Container zeigen und Ports 80/443 müssen erreichbar sein – Caddy holt automatisch ein TLS-Zertifikat."
            >
              <input
                value={domain}
                onChange={(e) => setDomain(e.target.value)}
                placeholder={installTarget.requires.domain.placeholder}
              />
            </Field>
          )}
          {installTarget.experimental && (
            <Notice kind="warn">
              Dieses Modul ist als experimentell markiert. Nach der Installation Logs prüfen; bei Problemen einfach
              wieder entfernen.
            </Notice>
          )}
          <p className="small muted">
            Die Installation läuft im Hintergrund (Image-Pull). Die Karte aktualisiert sich automatisch.
          </p>
        </Modal>
      )}

      {logs && (
        <Modal title={`Logs – ${logs.name}`} onClose={() => setLogs(null)}>
          <pre className="log-view">{logs.text}</pre>
        </Modal>
      )}

      {externalTarget && (
        <Modal
          title={`Externe URL – ${externalTarget.name}`}
          onClose={() => setExternalTarget(null)}
          footer={(
            <>
              {externalTarget.external_url && (
                <Button variant="ghost" onClick={() => saveExternal(true)}>URL entfernen</Button>
              )}
              <Button variant="ghost" onClick={() => setExternalTarget(null)}>Abbrechen</Button>
              <Button onClick={() => saveExternal(false)}>Speichern</Button>
            </>
          )}
        >
          <Field label="URL einer extern laufenden Instanz" hint="z. B. http://10.120.1.50:3000 – wird als Link in JuraValley angezeigt.">
            <input value={externalUrl} onChange={(e) => setExternalUrl(e.target.value)} placeholder="http://…" />
          </Field>
        </Modal>
      )}
    </div>
  );
}
