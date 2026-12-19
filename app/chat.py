"""Chat-Agent: direkte Fragen an Rechtsdatenbanken, Prüfungen, Steuerrechner & Module."""
from __future__ import annotations

import json
import uuid
from typing import Any, Awaitable, Callable

from . import db, legal, modules, providers, settings, taxcalc
from .checks import repo as repo_check
from .checks import website as website_check


class ChatError(RuntimeError):
    pass


SYSTEM_PROMPT = """Du bist der Assistent von JuraValley, einer deutschen Webanwendung für Rechts- und Steuerfragen.
Arbeitsregeln:
- Nutze für Fakten zu Urteilen, Gesetzen, Zitaten, Website-/Repository-Prüfungen, Steuerberechnungen und Modulen IMMER die verfügbaren Werkzeuge. Erfinde niemals Urteile, Aktenzeichen, ECLIs oder Gesetzestexte.
- Zitiere Quellen konkret: Gericht, Datum, Aktenzeichen/ECLI bei Urteilen; Gesetz und § bei Normen; bei Prüfberichten die Berichts-ID und Schweregrade.
- Antworte auf Deutsch, klar strukturiert und knapp. Gib bei rechtlichen/steuerlichen Bewertungen einen kurzen Hinweis, dass dies keine Rechtsberatung ist.
- Wenn ein Werkzeug einen Fehler liefert (z. B. Rate-Limit, nicht installiert), sage das offen und schlage eine Lösung vor.
- Für Website- oder GitHub-Prüfungen: rufe zuerst run_website_check bzw. run_repo_check auf und fasse danach die wichtigsten Findings nach Schweregrad zusammen."""


def _summarize_result(name: str, result: Any) -> str:
    try:
        text = json.dumps(result, ensure_ascii=False)
    except Exception:
        text = str(result)
    return f"{name}: {text[:500]}"


async def _tool_search_cases(args: dict) -> Any:
    res = await legal.search_cases(
        str(args.get("query") or ""),
        court_jurisdiction=str(args.get("court_jurisdiction") or ""),
        decision_type=str(args.get("decision_type") or ""),
        cited_law_book=str(args.get("cited_law_book") or ""),
        cited_law_section=str(args.get("cited_law_section") or ""),
        start_date=str(args.get("start_date") or ""),
        end_date=str(args.get("end_date") or ""),
        page_size=5,
    )
    return {
        "count": res["count"],
        "results": [
            {
                "id": r["id"],
                "court": r["court"],
                "date": r["date"],
                "decision_type": r["decision_type"],
                "snippets": r["snippets"][:2],
            }
            for r in res["results"][:5]
        ],
    }


async def _tool_get_case(args: dict) -> Any:
    case = await legal.get_case(int(args.get("id")))
    text = case["content_text"]
    return {
        "id": case["id"],
        "court": case["court"],
        "date": case["date"],
        "type": case["type"],
        "file_number": case["file_number"],
        "ecli": case["ecli"],
        "content_excerpt": text[:12000],
        "truncated": len(text) > 12000,
    }


async def _tool_search_laws(args: dict) -> Any:
    res = await legal.search_laws(
        str(args.get("query") or ""),
        book_code=str(args.get("book_code") or ""),
        page_size=5,
    )
    return {
        "count": res["count"],
        "results": [
            {"id": r["id"], "book_code": r["book_code"], "title": r["title"], "snippets": r["snippets"][:2]}
            for r in res["results"][:5]
        ],
    }


async def _tool_get_law(args: dict) -> Any:
    law = await legal.get_law(int(args.get("id")))
    text = law["content_text"]
    return {
        "id": law["id"],
        "book_code": law["book_code"],
        "section": law["section"],
        "title": law["title"],
        "content_excerpt": text[:12000],
        "truncated": len(text) > 12000,
    }


async def _tool_validate_citation(args: dict) -> Any:
    return await legal.validate_citation(
        str(args.get("citation") or ""), str(args.get("type") or "")
    )


async def _tool_search_law_toc(args: dict) -> Any:
    return await __import__("asyncio").to_thread(
        legal.search_toc, str(args.get("query") or ""), 10
    )


async def _tool_get_law_gii(args: dict) -> Any:
    slug = str(args.get("slug") or "").strip().lower()
    section_query = str(args.get("section_query") or "").strip()
    if section_query:
        return await legal.search_in_toc_law(slug, section_query, limit=5)
    law = await legal.fetch_toc_law(slug)
    return {
        "slug": slug,
        "title": law["title"],
        "short": law["short"],
        "stand": law["stand"],
        "section_count": law["section_count"],
        "sections": [
            {"label": s["label"], "title": s["title"]} for s in law["sections"][:70]
        ],
        "hint": "Nutze section_query, um den Text einzelner Abschnitte abzurufen.",
    }


def _compact_report(report: dict) -> dict:
    return {
        "report_id": report.get("id"),
        "kind": report.get("kind"),
        "target": report.get("target"),
        "score": report.get("score"),
        "risk_level": report.get("risk_level"),
        "summary": report.get("summary"),
        "findings": [
            {
                "severity": f.get("severity"),
                "title": f.get("title"),
                "detail": f.get("detail"),
                "recommendation": f.get("recommendation"),
            }
            for f in report.get("findings", [])[:20]
        ],
        "llm_summary": (report.get("llm") or {}).get("summary", ""),
    }


async def _tool_run_website_check(args: dict) -> Any:
    report = await website_check.run_website_check(
        str(args.get("url") or ""),
        max_pages=min(int(args.get("max_pages") or 6), 10),
        use_llm=bool(args.get("use_llm", True)),
    )
    return _compact_report(report)


async def _tool_run_repo_check(args: dict) -> Any:
    report = await repo_check.run_repo_check(
        str(args.get("repo") or ""),
        use_llm=bool(args.get("use_llm", True)),
        include_website=bool(args.get("include_website", True)),
    )
    return _compact_report(report)


async def _tool_get_report(args: dict) -> Any:
    row = db.one("SELECT * FROM reports WHERE id = ?", (int(args.get("id") or 0),))
    if not row:
        return {"error": "Bericht nicht gefunden."}
    try:
        data = json.loads(row["data"])
    except Exception:
        data = {}
    data.update({"id": row["id"], "kind": row["kind"], "target": row["target"], "created_at": row["created_at"]})
    return _compact_report(data)


async def _tool_tax_calculate(args: dict) -> Any:
    return await taxcalc.calculate(args)


async def _tool_module_status(_: dict) -> Any:
    import asyncio

    mods = await asyncio.to_thread(modules.list_modules)
    return [
        {
            "id": m["id"],
            "name": m["name"],
            "status": m["status"],
            "url": m.get("url", ""),
            "message": m.get("message", ""),
        }
        for m in mods
    ]


TOOLS: dict[str, Callable[[dict], Awaitable[Any]]] = {
    "search_cases": _tool_search_cases,
    "get_case": _tool_get_case,
    "search_laws": _tool_search_laws,
    "get_law": _tool_get_law,
    "validate_citation": _tool_validate_citation,
    "search_law_toc": _tool_search_law_toc,
    "get_law_gii": _tool_get_law_gii,
    "run_website_check": _tool_run_website_check,
    "run_repo_check": _tool_run_repo_check,
    "get_report": _tool_get_report,
    "tax_calculate": _tool_tax_calculate,
    "module_status": _tool_module_status,
}


def _fn(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
            },
        },
    }


TOOL_SPECS = [
    _fn(
        "search_cases",
        "Volltextsuche in deutschen Gerichtsentscheidungen (Open Legal Data, >400.000 Urteile/Beschlüsse).",
        {
            "query": {"type": "string", "description": "Suchbegriff(e)"},
            "court_jurisdiction": {"type": "string", "description": "z. B. ordentliche Gerichtsbarkeit"},
            "decision_type": {"type": "string", "description": "z. B. Urteil, Beschluss"},
            "cited_law_book": {"type": "string", "description": "Gesetzbuch-Code, z. B. bgb"},
            "cited_law_section": {"type": "string", "description": "Paragraf, z. B. 823"},
            "start_date": {"type": "string", "description": "YYYY-MM-DD"},
            "end_date": {"type": "string", "description": "YYYY-MM-DD"},
        },
        ["query"],
    ),
    _fn(
        "get_case",
        "Lädt eine Gerichtsentscheidung im Volltext (gekürzt) anhand der ID aus search_cases.",
        {"id": {"type": "integer"}}, ["id"],
    ),
    _fn(
        "search_laws",
        "Volltextsuche in Gesetzesabschnitten über Open Legal Data.",
        {
            "query": {"type": "string"},
            "book_code": {"type": "string", "description": "z. B. BGB, StGB, GG"},
        },
        ["query"],
    ),
    _fn(
        "get_law",
        "Lädt einen Gesetzesabschnitt anhand der ID aus search_laws.",
        {"id": {"type": "integer"}}, ["id"],
    ),
    _fn(
        "validate_citation",
        "Prüft eine freie deutsche Rechtszitat-Angabe (z. B. '§ 823 BGB') gegen die Datenbank.",
        {
            "citation": {"type": "string"},
            "type": {"type": "string", "description": "optional: law oder case"},
        },
        ["citation"],
    ),
    _fn(
        "search_law_toc",
        "Sucht amtliche Gesetzestitel (gesetze-im-internet.de) nach Stichwort und liefert Slugs.",
        {"query": {"type": "string"}}, ["query"],
    ),
    _fn(
        "get_law_gii",
        "Lädt ein amtliches Gesetz von gesetze-im-internet.de per Slug. Ohne section_query: Inhaltsverzeichnis; mit section_query: passende Abschnitte im Volltext.",
        {
            "slug": {"type": "string", "description": "z. B. bgb, gg, stgb"},
            "section_query": {"type": "string", "description": "optional: Stichwort/§ zum Abschnitt"},
        },
        ["slug"],
    ),
    _fn(
        "run_website_check",
        "Prüft eine Website (Impressum, Datenschutz, Tracker, Cookies, HTTPS) und speichert einen Prüfbericht.",
        {
            "url": {"type": "string"},
            "max_pages": {"type": "integer", "description": "1-10, Standard 6"},
            "use_llm": {"type": "boolean"},
        },
        ["url"],
    ),
    _fn(
        "run_repo_check",
        "Prüft ein öffentliches GitHub-Repository auf Lizenz, Copyleft, Abhängigkeiten, Secrets und Website-Bezug und speichert einen Prüfbericht.",
        {
            "repo": {"type": "string", "description": "owner/repo oder GitHub-URL"},
            "use_llm": {"type": "boolean"},
            "include_website": {"type": "boolean"},
        },
        ["repo"],
    ),
    _fn(
        "get_report",
        "Lädt die Zusammenfassung eines gespeicherten Prüfberichts (Website oder Repository).",
        {"id": {"type": "integer"}}, ["id"],
    ),
    _fn(
        "tax_calculate",
        "Berechnet Einkommensteuer und Sozialversicherungsbeiträge für einen Beispielhaushalt mit GETTSIM (Deutschland).",
        {
            "year": {"type": "integer", "description": "Steuerjahr, z. B. 2025"},
            "marital_status": {"type": "string", "enum": ["single", "married"]},
            "gross1": {"type": "number", "description": "Bruttojahreseinkommen Person 1 in Euro"},
            "gross2": {"type": "number", "description": "Bruttojahreseinkommen Person 2 (nur verheiratet)"},
            "children": {"type": "integer", "description": "Kinderzahl 0-4"},
            "capital": {"type": "number", "description": "Kapitalerträge pro Jahr"},
        },
        ["year", "marital_status", "gross1"],
    ),
    _fn(
        "module_status",
        "Liefert den Status der optionalen Docker-Module (DocuSeal, Haben, Probo, OpenContracts).",
        {}, [],
    ),
]


async def execute_tool(name: str, args: dict) -> Any:
    fn = TOOLS.get(name)
    if not fn:
        return {"error": f"Unbekanntes Werkzeug: {name}"}
    try:
        return await fn(args if isinstance(args, dict) else {})
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def _ensure_session(session_id: str | None, first_message: str) -> str:
    sid = (session_id or "").strip() or uuid.uuid4().hex
    existing = db.one("SELECT id FROM chat_sessions WHERE id = ?", (sid,))
    if not existing:
        now = db.now_iso()
        db.execute(
            "INSERT INTO chat_sessions(id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (sid, first_message.strip()[:80] or "Neuer Chat", now, now),
        )
    return sid


def list_sessions() -> list[dict]:
    return db.query(
        "SELECT s.id, s.title, s.created_at, s.updated_at, "
        "(SELECT COUNT(*) FROM chat_messages m WHERE m.session_id = s.id) AS message_count "
        "FROM chat_sessions s ORDER BY s.updated_at DESC LIMIT 100"
    )


def get_session(session_id: str) -> dict | None:
    session = db.one("SELECT * FROM chat_sessions WHERE id = ?", (session_id,))
    if not session:
        return None
    rows = db.query(
        "SELECT role, content, meta, created_at FROM chat_messages WHERE session_id = ? ORDER BY id",
        (session_id,),
    )
    messages = []
    for row in rows:
        try:
            meta = json.loads(row["meta"]) if row["meta"] else {}
        except Exception:
            meta = {}
        messages.append({
            "role": row["role"],
            "content": row["content"],
            "meta": meta,
            "created_at": row["created_at"],
        })
    return {"session": session, "messages": messages}


def delete_session(session_id: str) -> None:
    db.execute("DELETE FROM chat_messages WHERE session_id = ?", (session_id,))
    db.execute("DELETE FROM chat_sessions WHERE id = ?", (session_id,))


async def run_chat(
    message: str,
    session_id: str | None = None,
    provider: str = "auto",
    model: str = "",
) -> dict:
    message = (message or "").strip()
    if not message:
        raise ChatError("Leere Nachricht.")
    prov, mod = providers.resolve_provider(provider, model)
    if not prov:
        raise ChatError(
            "Kein LLM konfiguriert. Bitte in den Einstellungen einen OpenRouter-API-Key "
            "oder eine Ollama-URL hinterlegen."
        )
    sid = _ensure_session(session_id, message)
    history_rows = db.query(
        "SELECT role, content FROM chat_messages WHERE session_id = ? ORDER BY id DESC LIMIT 20",
        (sid,),
    )
    history_rows.reverse()
    messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
    for row in history_rows:
        messages.append({"role": row["role"], "content": row["content"]})
    messages.append({"role": "user", "content": message})
    db.execute(
        "INSERT INTO chat_messages(session_id, role, content, meta, created_at) VALUES (?, ?, ?, ?, ?)",
        (sid, "user", message, json.dumps({}, ensure_ascii=False), db.now_iso()),
    )

    trace: list[dict] = []
    reply = ""
    try:
        for _step in range(6):
            response = await providers.chat_completion(prov, mod, messages, tools=TOOL_SPECS)
            calls = response.get("tool_calls") or []
            if not calls:
                reply = (response.get("content") or "").strip() or "(Keine Antwort erzeugt.)"
                break
            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": response.get("content") or "",
                "tool_calls": [
                    {
                        "id": call["id"],
                        "type": "function",
                        "function": {
                            "name": call["name"],
                            "arguments": json.dumps(call["arguments"], ensure_ascii=False),
                        },
                    }
                    for call in calls
                ],
            }
            messages.append(assistant_msg)
            for call in calls:
                result = await execute_tool(call["name"], call["arguments"])
                trace.append({
                    "tool": call["name"],
                    "arguments": call["arguments"],
                    "result_preview": _summarize_result(call["name"], result),
                })
                messages.append({
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": json.dumps(result, ensure_ascii=False)[:14000],
                })
        else:
            reply = "Maximale Zahl an Werkzeugschritten erreicht – bitte Frage konkreter stellen."
    except providers.LLMError as exc:
        raise ChatError(str(exc)) from exc

    meta = {"provider": prov, "model": mod, "trace": trace}
    db.execute(
        "INSERT INTO chat_messages(session_id, role, content, meta, created_at) VALUES (?, ?, ?, ?, ?)",
        (sid, "assistant", reply, json.dumps(meta, ensure_ascii=False), db.now_iso()),
    )
    db.execute(
        "UPDATE chat_sessions SET updated_at = ? WHERE id = ?", (db.now_iso(), sid)
    )
    return {
        "session_id": sid,
        "reply": reply,
        "provider": prov,
        "model": mod,
        "trace": trace,
    }
