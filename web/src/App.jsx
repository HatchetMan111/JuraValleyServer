import React, { useEffect, useState } from "react";
import { getJSON } from "./api.js";
import DashboardPage from "./pages/DashboardPage.jsx";
import LegalPage from "./pages/LegalPage.jsx";
import EinvoicePage from "./pages/EinvoicePage.jsx";
import TaxPage from "./pages/TaxPage.jsx";
import ChecksPage from "./pages/ChecksPage.jsx";
import ReportsPage from "./pages/ReportsPage.jsx";
import ChatPage from "./pages/ChatPage.jsx";
import ModulesPage from "./pages/ModulesPage.jsx";
import SettingsPage from "./pages/SettingsPage.jsx";

const NAV = [
  { id: "dashboard", label: "Dashboard", icon: "◈" },
  { id: "legal", label: "Gesetze & Urteile", icon: "§" },
  { id: "einvoice", label: "E-Rechnung", icon: "🧾" },
  { id: "tax", label: "Steuerrechner", icon: "€" },
  { id: "checks", label: "Website / Repo-Check", icon: "✓" },
  { id: "reports", label: "Prüfberichte", icon: "🗂" },
  { id: "chat", label: "Frag die Daten", icon: "💬" },
  { id: "modules", label: "Module", icon: "🧩" },
  { id: "settings", label: "Einstellungen", icon: "⚙" },
];

const PAGES = {
  dashboard: DashboardPage,
  legal: LegalPage,
  einvoice: EinvoicePage,
  tax: TaxPage,
  checks: ChecksPage,
  reports: ReportsPage,
  chat: ChatPage,
  modules: ModulesPage,
  settings: SettingsPage,
};

function initialPage() {
  const hash = (window.location.hash || "").replace(/^#\/?/, "").split("?")[0];
  return PAGES[hash] ? hash : "dashboard";
}

export default function App() {
  const [page, setPage] = useState(initialPage);
  const [params, setParams] = useState({});
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [version, setVersion] = useState("");

  function navigate(target, nextParams = {}) {
    if (!PAGES[target]) target = "dashboard";
    setPage(target);
    setParams(nextParams);
    setSidebarOpen(false);
    try {
      window.history.replaceState(null, "", `#${target}`);
    } catch {
      window.location.hash = target;
    }
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  useEffect(() => {
    getJSON("/health").then((d) => setVersion(d.version || "")).catch(() => {});
    const handler = (e) => navigate(e.detail || "dashboard");
    window.addEventListener("jv-navigate", handler);
    const onHash = () => {
      const target = initialPage();
      setPage((cur) => (cur === target ? cur : target));
    };
    window.addEventListener("hashchange", onHash);
    return () => {
      window.removeEventListener("jv-navigate", handler);
      window.removeEventListener("hashchange", onHash);
    };
  }, []);

  const Page = PAGES[page] || DashboardPage;

  return (
    <div className="app-shell">
      <aside className={`sidebar ${sidebarOpen ? "open" : ""}`}>
        <div className="sidebar-brand" onClick={() => navigate("dashboard")} role="button" tabIndex={0}>
          <div className="brand-mark">JV</div>
          <div className="brand-text">
            <strong>JuraValley</strong>
            <span>Recht · Steuer · Compliance</span>
          </div>
        </div>
        <nav className="nav-list" aria-label="Hauptnavigation">
          {NAV.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`nav-item ${page === item.id ? "active" : ""}`}
              onClick={() => navigate(item.id)}
            >
              <span className="nav-icon" aria-hidden="true">{item.icon}</span>
              <span>{item.label}</span>
            </button>
          ))}
        </nav>
        <div className="sidebar-footer">
          <span>Open Legal Data · KoSIT · GETTSIM</span>
          <span>v{version || "0.1.0"} · LAN-Modus</span>
        </div>
      </aside>
      {sidebarOpen && <div className="sidebar-overlay" onClick={() => setSidebarOpen(false)} />}

      <div className="main-area">
        <div className="mobile-bar">
          <button type="button" className="menu-btn" onClick={() => setSidebarOpen(true)} aria-label="Menü öffnen">☰</button>
          <strong>JuraValley</strong>
          <span className="badge tone-neutral">{NAV.find((n) => n.id === page)?.label || ""}</span>
        </div>
        <main className="content">
          <Page navigate={navigate} params={params} />
          <footer className="app-footer">
            <span>JuraValley · Automatisierte Vorprüfungen und KI-Antworten sind keine Rechts- oder Steuerberatung.</span>
          </footer>
        </main>
      </div>
    </div>
  );
}
