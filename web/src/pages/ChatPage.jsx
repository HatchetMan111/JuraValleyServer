import React, { useEffect, useRef, useState } from "react";
import { delJSON, getJSON, postJSON, formatDate } from "../api.js";
import { Button, Notice, Select, Spinner } from "../components/ui.jsx";

const PROVIDER_LABEL = {
  auto: "Automatisch (OpenRouter bevorzugt)",
  openrouter: "OpenRouter (Cloud)",
  ollama: "Ollama (LAN)",
};

export default function ChatPage({ params, navigate }) {
  const [providerStatus, setProviderStatus] = useState(null);
  const [provider, setProvider] = useState("auto");
  const [model, setModel] = useState("");
  const [models, setModels] = useState([]);
  const [modelError, setModelError] = useState("");
  const [sessions, setSessions] = useState([]);
  const [sessionId, setSessionId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState(params?.prefill || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [loadingSession, setLoadingSession] = useState(false);
  const bottomRef = useRef(null);

  async function loadStatus() {
    try {
      const st = await getJSON("/api/providers/status");
      setProviderStatus(st);
      if (st.openrouter?.configured && !st.ollama?.configured) {
        setProvider("openrouter");
        setModel(st.openrouter.model || "");
      } else if (st.ollama?.configured && !st.openrouter?.configured) {
        setProvider("ollama");
        setModel(st.ollama.model || "");
      } else if (st.openrouter?.configured) {
        setProvider("openrouter");
        setModel(st.openrouter.model || "");
      }
    } catch (err) {
      setError(err.message);
    }
  }

  async function loadSessions() {
    try {
      const res = await getJSON("/api/chat/sessions");
      setSessions(res.sessions || []);
    } catch {
      /* still usable */
    }
  }

  useEffect(() => {
    loadStatus();
    loadSessions();
  }, []);

  useEffect(() => {
    let active = true;
    setModels([]);
    setModelError("");
    if (provider === "auto") return undefined;
    const endpoint = provider === "ollama"
      ? "/api/providers/models?provider=ollama"
      : "/api/providers/models?provider=openrouter";
    getJSON(endpoint)
      .then((res) => {
        if (!active) return;
        let list = (res.models || []).map((m) =>
          typeof m === "string"
            ? { value: m, label: m }
            : { value: m.id, label: `${m.id}${m.free ? " · free" : ""}` }
        );
        setModels(list);
        setModel((current) => (current && list.some((m) => m.value === current) ? current : (list[0]?.value || "")));
      })
      .catch((err) => active && setModelError(err.message));
    return () => { active = false; };
  }, [provider]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, busy]);

  async function openSession(id) {
    setLoadingSession(true);
    setError("");
    try {
      const res = await getJSON(`/api/chat/sessions/${id}`);
      setSessionId(id);
      setMessages(res.messages || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoadingSession(false);
    }
  }

  function newChat() {
    setSessionId(null);
    setMessages([]);
    setError("");
  }

  async function removeSession(id, ev) {
    ev?.stopPropagation();
    try {
      await delJSON(`/api/chat/sessions/${id}`);
      if (sessionId === id) newChat();
      loadSessions();
    } catch (err) {
      setError(err.message);
    }
  }

  async function send(textOverride) {
    const text = (textOverride ?? input).trim();
    if (!text || busy) return;
    if (provider !== "auto" && !model) {
      setError("Bitte zuerst ein Modell auswählen (oder Provider auf Automatisch stellen).");
      return;
    }
    setBusy(true);
    setError("");
    setMessages((prev) => [...prev, { role: "user", content: text }]);
    setInput("");
    try {
      const res = await postJSON("/api/chat", {
        message: text,
        session_id: sessionId,
        provider,
        model: provider === "auto" ? "" : model,
      });
      setSessionId(res.session_id);
      setMessages((prev) => [...prev, {
        role: "assistant",
        content: res.reply,
        meta: { provider: res.provider, model: res.model, trace: res.trace, created_at: new Date().toISOString() },
      }]);
      loadSessions();
    } catch (err) {
      setError(err.message);
      setMessages((prev) => prev.slice(0, -1));
      setInput(text);
    } finally {
      setBusy(false);
    }
  }

  function onKeyDown(e) {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      send();
    }
  }

  const st = providerStatus;
  const noProvider = st && !st.openrouter?.configured && !st.ollama?.configured;

  return (
    <div className="page chat-page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Frag die Daten</p>
          <h1>Chat</h1>
          <p className="muted">
            Direkte Fragen an Urteile, Gesetze, Zitate, Website-/Repo-Prüfungen, den Steuerrechner und den Modul-Status.
            Der Assistent nutzt Werkzeuge statt zu raten – mit Quellenangaben.
          </p>
        </div>
      </header>

      {noProvider && (
        <Notice kind="warn">
          Kein LLM konfiguriert. In den <button className="link-btn" onClick={() => navigate?.("settings")}>Einstellungen</button> einen
          OpenRouter-API-Key oder eine Ollama-URL (LAN) hinterlegen.
        </Notice>
      )}
      {error && <Notice kind="error">{error}</Notice>}

      <div className="chat-layout">
        <aside className="chat-sidebar">
          <div className="row space-between center">
            <strong>Chats</strong>
            <Button variant="ghost" onClick={newChat}>+ Neu</Button>
          </div>
          <div className="session-list">
            {sessions.length === 0 && <p className="small muted">Noch keine Chats.</p>}
            {sessions.map((s) => (
              <button
                key={s.id}
                type="button"
                className={`session-item ${s.id === sessionId ? "active" : ""}`}
                onClick={() => openSession(s.id)}
              >
                <span className="session-title">{s.title}</span>
                <span className="small muted">{formatDate(s.updated_at)}</span>
                <span
                  className="session-del"
                  role="button"
                  tabIndex={0}
                  title="Chat löschen"
                  onClick={(e) => removeSession(s.id, e)}
                  onKeyDown={(e) => e.key === "Enter" && removeSession(s.id, e)}
                >✕</span>
              </button>
            ))}
          </div>
        </aside>

        <section className="chat-main">
          <div className="chat-toolbar">
            <Select
              value={provider}
              onChange={setProvider}
              options={[
                { value: "auto", label: PROVIDER_LABEL.auto },
                { value: "openrouter", label: `${PROVIDER_LABEL.openrouter}${st?.openrouter?.configured ? "" : " – kein Key"}` },
                { value: "ollama", label: `${PROVIDER_LABEL.ollama}${st?.ollama?.configured ? "" : " – nicht konfiguriert"}` },
              ]}
            />
            {provider !== "auto" && (
              <Select
                value={model}
                onChange={setModel}
                options={models.length ? models : [{ value: model, label: model || "Modelle laden …" }]}
              />
            )}
            {providerStatus?.ollama?.configured && providerStatus.ollama.reachable === false && (
              <span className="small muted">Ollama nicht erreichbar</span>
            )}
          </div>
          {modelError && <Notice kind="warn">{modelError}</Notice>}

          <div className="messages">
            {loadingSession && <Spinner label="Chat wird geladen …" />}
            {!loadingSession && messages.length === 0 && (
              <div className="chat-empty">
                <h3>Was möchtest du prüfen?</h3>
                <p className="small muted">Beispiele:</p>
                <div className="suggestion-grid">
                  {[
                    "Suche Urteile zu Mietminderung wegen Schimmel und fasse die wichtigsten zusammen.",
                    "Prüfe https://example.de auf Impressum, Datenschutz und Tracker.",
                    "Prüfe das GitHub-Repo Speicherstadt/haben auf Lizenzpflichten und Abhängigkeiten.",
                    "Berechne die Steuer für 60.000 € Brutto, ledig, 2025.",
                    "Prüfe das Zitat „§ 823 BGB“.",
                  ].map((s) => (
                    <button key={s} type="button" className="suggestion" onClick={() => setInput(s)}>{s}</button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((m, i) => (
              <div key={i} className={`message ${m.role}`}>
                <div className="message-head">
                  <strong>{m.role === "user" ? "Du" : "JuraValley"}</strong>
                  {m.meta?.provider && (
                    <span className="small muted">{m.meta.provider} · {m.meta.model}</span>
                  )}
                </div>
                <div className="message-content">{m.content}</div>
                {m.meta?.trace?.length > 0 && (
                  <details className="trace">
                    <summary>{m.meta.trace.length} Werkzeugschritt(e) anzeigen</summary>
                    {m.meta.trace.map((t, j) => (
                      <div key={j} className="trace-step">
                        <code>{t.tool}({JSON.stringify(t.arguments)})</code>
                        <p className="small muted">{t.result_preview}</p>
                      </div>
                    ))}
                  </details>
                )}
              </div>
            ))}
            {busy && (
              <div className="message assistant">
                <div className="message-head"><strong>JuraValley</strong></div>
                <Spinner label="Denkt nach und fragt ggf. Datenbanken ab …" />
              </div>
            )}
            <div ref={bottomRef} />
          </div>

          <div className="chat-input">
            <textarea
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={onKeyDown}
              placeholder="Frage zu Gesetzen, Urteilen, Prüfungen, Steuern … (Strg+Enter senden)"
              rows={3}
            />
            <Button onClick={() => send()} disabled={busy || !input.trim()}>{busy ? "…" : "Senden"}</Button>
          </div>
          <p className="small muted">Keine Rechtsberatung. Antworten können Fehler enthalten – Quellen prüfen.</p>
        </section>
      </div>
    </div>
  );
}
