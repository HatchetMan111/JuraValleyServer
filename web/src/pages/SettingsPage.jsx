import React, { useEffect, useState } from "react";
import { getJSON, postJSON, putJSON } from "../api.js";
import { Button, Card, Field, Notice, Spinner } from "../components/ui.jsx";

export default function SettingsPage() {
  const [pub, setPub] = useState(null);
  const [status, setStatus] = useState(null);
  const [form, setForm] = useState({
    openrouter_api_key: "",
    openrouter_model: "",
    ollama_url: "",
    ollama_model: "",
    oldp_api_token: "",
    github_token: "",
  });
  const [orModels, setOrModels] = useState([]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [testing, setTesting] = useState("");

  async function load() {
    try {
      const [settings, prov] = await Promise.all([
        getJSON("/api/settings"),
        getJSON("/api/providers/status"),
      ]);
      setPub(settings);
      setStatus(prov);
      setForm((prev) => ({
        ...prev,
        openrouter_model: settings.openrouter_model || "",
        ollama_url: settings.ollama_url || "",
        ollama_model: settings.ollama_model || "",
      }));
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => { load(); }, []);

  const set = (key) => (value) => setForm((prev) => ({ ...prev, [key]: value }));

  async function save(e) {
    e?.preventDefault();
    setBusy(true);
    setNotice("");
    setError("");
    try {
      const payload = { ...form };
      const saved = await putJSON("/api/settings", payload);
      setPub(saved);
      setForm((prev) => ({ ...prev, openrouter_api_key: "", oldp_api_token: "", github_token: "" }));
      setNotice("Einstellungen gespeichert.");
      const prov = await getJSON("/api/providers/status");
      setStatus(prov);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function testOllama() {
    setTesting("ollama");
    setNotice("");
    setError("");
    try {
      const res = await postJSON("/api/settings/test-ollama", { url: form.ollama_url.trim() || undefined });
      setNotice(`Ollama erreichbar – ${res.models.length} Modell(e): ${res.models.slice(0, 8).join(", ")}${res.models.length > 8 ? " …" : ""}`);
    } catch (err) {
      setError(`Ollama-Test: ${err.message}`);
    } finally {
      setTesting("");
    }
  }

  async function testOpenRouter() {
    setTesting("openrouter");
    setNotice("");
    setError("");
    try {
      const res = await postJSON("/api/settings/test-openrouter", {
        api_key: form.openrouter_api_key.trim() || undefined,
      });
      setOrModels(res.models || []);
      setNotice(`OpenRouter erreichbar – ${res.count} Modelle (${res.free_count} kostenlos). Modellvorschläge geladen.`);
    } catch (err) {
      setError(`OpenRouter-Test: ${err.message}`);
    } finally {
      setTesting("");
    }
  }

  if (!pub) return <div className="page"><Spinner label="Einstellungen werden geladen …" /></div>;

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Konfiguration</p>
          <h1>Einstellungen</h1>
          <p className="muted">
            Schlüssel und URLs werden lokal im Container gespeichert (SQLite, root-/Dienstbenutzer-Rechte).
            Geheimnisse werden nur maskiert angezeigt und nie im Klartext zurückgegeben.
          </p>
        </div>
      </header>
      {notice && <Notice kind="ok">{notice}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}

      <form onSubmit={save}>
        <div className="two-col">
          <Card title="OpenRouter (Cloud-LLM)" subtitle="Für Chat, Prüf-Bewertungen und Agenten – Key von openrouter.ai">
            <Field
              label="API-Key"
              hint={pub.openrouter_api_key_set ? `gesetzt (${pub.openrouter_api_key_hint}) – leer lassen zum Beibehalten` : "noch kein Key gesetzt"}
            >
              <input
                type="password"
                autoComplete="new-password"
                value={form.openrouter_api_key}
                onChange={(e) => set("openrouter_api_key")(e.target.value)}
                placeholder={pub.openrouter_api_key_set ? "•••••••• (gesetzt)" : "sk-or-v1-…"}
              />
            </Field>
            <Field label="Standard-Modell" hint="z. B. openai/gpt-4o-mini – oder Modelle laden und auswählen">
              <input
                value={form.openrouter_model}
                onChange={(e) => set("openrouter_model")(e.target.value)}
                placeholder="openai/gpt-4o-mini"
                list="or-models"
              />
              <datalist id="or-models">
                {orModels.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
              </datalist>
            </Field>
            <div className="row gap wrap">
              <Button variant="ghost" onClick={testOpenRouter} disabled={testing === "openrouter"}>
                {testing === "openrouter" ? "Teste …" : "Verbindung testen & Modelle laden"}
              </Button>
            </div>
            {orModels.length > 0 && (
              <Field label="Modell aus Vorschlagsliste">
                <select value="" onChange={(e) => e.target.value && set("openrouter_model")(e.target.value)}>
                  <option value="">— {orModels.length} Modelle, bitte wählen —</option>
                  {orModels.map((m) => (
                    <option key={m.id} value={m.id}>{m.id}{m.free ? " (free)" : ""}</option>
                  ))}
                </select>
              </Field>
            )}
          </Card>

          <Card title="Ollama (LAN)" subtitle="Bestehende Ollama-Instanz im Netzwerk – kein lokales Modell im Container">
            <Field label="Ollama-URL" hint="z. B. http://10.120.1.50:11434">
              <input
                value={form.ollama_url}
                onChange={(e) => set("ollama_url")(e.target.value)}
                placeholder="http://10.120.1.50:11434"
              />
            </Field>
            <Field label="Standard-Modell" hint={status?.ollama?.reachable ? `erreichbar · ${status.ollama.models.length} Modell(e)` : status?.ollama?.error || "wird beim Testen erkannt"}>
              <input
                value={form.ollama_model}
                onChange={(e) => set("ollama_model")(e.target.value)}
                placeholder="llama3.2:3b"
                list="ollama-models"
              />
              <datalist id="ollama-models">
                {(status?.ollama?.models || []).map((m) => <option key={m} value={m} />)}
              </datalist>
            </Field>
            <div className="row gap wrap">
              <Button variant="ghost" onClick={testOllama} disabled={testing === "ollama"}>
                {testing === "ollama" ? "Teste …" : "Ollama-Verbindung testen"}
              </Button>
            </div>
            {status?.ollama?.models?.length > 0 && (
              <p className="small muted">Verfügbare Modelle: {status.ollama.models.slice(0, 10).join(", ")}{status.ollama.models.length > 10 ? " …" : ""}</p>
            )}
          </Card>
        </div>

        <Card title="Datenquellen & Tokens (optional)">
          <div className="two-col">
            <Field
              label="Open Legal Data API-Token"
              hint={pub.oldp_api_token_set ? `gesetzt (${pub.oldp_api_token_hint}) – leer lassen zum Beibehalten` : "anonym 100 Anfragen/Tag; mit kostenlosem Account 1.000/Stunde"}
            >
              <input
                type="password"
                autoComplete="new-password"
                value={form.oldp_api_token}
                onChange={(e) => set("oldp_api_token")(e.target.value)}
                placeholder={pub.oldp_api_token_set ? "•••••••• (gesetzt)" : "Token von de.openlegaldata.io"}
              />
            </Field>
            <Field
              label="GitHub-Token (optional)"
              hint={pub.github_token_set ? `gesetzt (${pub.github_token_hint}) – leer lassen zum Beibehalten` : "erhöht API-Limit und erlaubt private Repos"}
            >
              <input
                type="password"
                autoComplete="new-password"
                value={form.github_token}
                onChange={(e) => set("github_token")(e.target.value)}
                placeholder={pub.github_token_set ? "•••••••• (gesetzt)" : "ghp_… / github_pat_…"}
              />
            </Field>
          </div>
        </Card>

        <div className="row gap wrap" style={{ marginTop: "0.5rem" }}>
          <Button type="submit" disabled={busy}>{busy ? "Speichere …" : "Einstellungen speichern"}</Button>
          <Button variant="ghost" onClick={load}>Zurücksetzen</Button>
        </div>
      </form>
    </div>
  );
}
