"""Prüf-Regeln: Findings, Scoring und Report-Speicherung."""
from __future__ import annotations

import json

from .. import db

WEIGHTS = {"high": 25, "medium": 10, "low": 4, "info": 0}


def finding(
    fid: str,
    severity: str,
    category: str,
    title: str,
    detail: str,
    *,
    evidence: list[str] | None = None,
    recommendation: str = "",
    law: str = "",
) -> dict:
    if severity not in WEIGHTS:
        severity = "info"
    return {
        "id": fid,
        "severity": severity,
        "category": category,
        "title": title,
        "detail": detail,
        "evidence": [e for e in (evidence or []) if e][:8],
        "recommendation": recommendation,
        "law": law,
    }


def dedupe(findings: list[dict]) -> list[dict]:
    seen: set[tuple[str, str]] = set()
    out: list[dict] = []
    for item in findings:
        key = (item.get("id", ""), item.get("title", ""))
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    order = {"high": 0, "medium": 1, "low": 2, "info": 3}
    out.sort(key=lambda f: order.get(f.get("severity", "info"), 3))
    return out


def score_findings(findings: list[dict]) -> tuple[int, str]:
    high = sum(1 for f in findings if f["severity"] == "high")
    medium = sum(1 for f in findings if f["severity"] == "medium")
    low = sum(1 for f in findings if f["severity"] == "low")
    score = max(0, min(100, 100 - high * 25 - medium * 10 - low * 4))
    if high > 0 or score < 60:
        risk = "hoch"
    elif medium > 0 or score < 85:
        risk = "mittel"
    else:
        risk = "niedrig"
    return score, risk


def save_report(kind: str, target: str, data: dict) -> int:
    findings = data.get("findings", [])
    score, risk = score_findings(findings)
    data["score"] = score
    data["risk_level"] = risk
    summary = data.get("summary") or data.get("llm", {}).get("summary") or ""
    report_id = db.execute(
        "INSERT INTO reports(kind, target, risk_level, score, summary, data, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            kind,
            target,
            risk,
            score,
            summary,
            json.dumps(data, ensure_ascii=False),
            db.now_iso(),
        ),
    )
    data["id"] = report_id
    db.execute(
        "UPDATE reports SET data = ? WHERE id = ?",
        (json.dumps(data, ensure_ascii=False), report_id),
    )
    return report_id


def report_to_dict(row: dict) -> dict:
    try:
        data = json.loads(row.get("data") or "{}")
    except Exception:
        data = {}
    data.update({
        "id": row["id"],
        "kind": row["kind"],
        "target": row["target"],
        "risk_level": row["risk_level"],
        "score": row["score"],
        "summary": row["summary"],
        "created_at": row["created_at"],
    })
    return data
