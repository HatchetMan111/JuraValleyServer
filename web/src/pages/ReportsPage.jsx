import React, { useEffect, useState } from "react";
import { getJSON, formatDate } from "../api.js";
import { Button, Card, Empty, Notice, RiskBadge, Select, Spinner } from "../components/ui.jsx";
import ReportView from "../components/ReportView.jsx";

export default function ReportsPage({ navigate, params }) {
  const [kind, setKind] = useState("");
  const [reports, setReports] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [detail, setDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);

  async function loadList(filter = kind) {
    setLoading(true);
    setError("");
    try {
      const qs = new URLSearchParams({ limit: "100" });
      if (filter) qs.set("kind", filter);
      const res = await getJSON(`/api/checks/reports?${qs.toString()}`);
      setReports(res.reports || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function openReport(id) {
    setDetailLoading(true);
    setError("");
    try {
      setDetail(await getJSON(`/api/checks/reports/${id}`));
    } catch (err) {
      setError(err.message);
    } finally {
      setDetailLoading(false);
    }
  }

  useEffect(() => {
    loadList("");
    if (params?.reportId) openReport(params.reportId);
  }, [params?.reportId]);

  const ask = (report) => navigate("chat", {
    prefill: `Fasse den Prüfbericht #${report.id} (${report.target}) zusammen und gib konkrete Empfehlungen.`,
  });

  if (detail || detailLoading) {
    return (
      <div className="page">
        {detailLoading && <Spinner label="Lade Bericht …" />}
        {error && <Notice kind="error">{error}</Notice>}
        {detail && (
          <ReportView
            report={detail}
            onBack={() => { setDetail(null); loadList(kind); }}
            onAsk={ask}
          />
        )}
      </div>
    );
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Prüfarchiv</p>
          <h1>Prüfberichte</h1>
          <p className="muted">Alle gespeicherten Website- und Repository-Prüfungen inklusive Findings, Score und KI-Einschätzung.</p>
        </div>
      </header>
      <Card
        title={`Berichte (${reports.length})`}
        actions={
          <div className="row gap">
            <Select
              value={kind}
              onChange={(value) => { setKind(value); loadList(value); }}
              options={[
                { value: "", label: "alle Arten" },
                { value: "website", label: "Websites" },
                { value: "repo", label: "Repositories" },
              ]}
            />
            <Button variant="ghost" onClick={() => loadList(kind)}>Aktualisieren</Button>
          </div>
        }
      >
        {error && <Notice kind="error">{error}</Notice>}
        {loading ? <Spinner /> : reports.length === 0 ? (
          <Empty>Noch keine Prüfberichte vorhanden.</Empty>
        ) : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>#</th><th>Art</th><th>Ziel</th><th>Ergebnis</th><th>Zusammenfassung</th><th>Datum</th></tr></thead>
              <tbody>
                {reports.map((r) => (
                  <tr key={r.id} className="clickable" onClick={() => openReport(r.id)}>
                    <td>{r.id}</td>
                    <td>{r.kind === "website" ? "Website" : "Repo"}</td>
                    <td className="truncate">{r.target}</td>
                    <td><RiskBadge level={r.risk_level} /> <span className="small muted">{r.score ?? "–"}/100</span></td>
                    <td className="small truncate">{r.summary}</td>
                    <td className="small">{formatDate(r.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
