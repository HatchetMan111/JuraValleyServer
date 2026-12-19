"""JuraValley – FastAPI-Backend (Rechtsdaten, E-Rechnung, Steuer, Prüfungen, Chat, Module)."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel

from . import chat, config, db, einvoice, legal, modules, providers, settings, taxcalc
from .checks import report_to_dict
from .checks.repo import run_repo_check
from .checks.website import CheckError, run_website_check


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    config.ensure_dirs()
    yield


app = FastAPI(title=config.APP_NAME, version=config.APP_VERSION, lifespan=lifespan)


class WebsiteCheckBody(BaseModel):
    url: str
    max_pages: int = 6
    use_llm: bool = True
    provider: str = ""
    model: str = ""


class RepoCheckBody(BaseModel):
    repo: str
    use_llm: bool = True
    include_website: bool = True
    provider: str = ""
    model: str = ""


class ChatBody(BaseModel):
    message: str
    session_id: str | None = None
    provider: str = "auto"
    model: str = ""


class TaxBody(BaseModel):
    year: int = 2025
    marital_status: str = "single"
    gross1: float = 0
    gross2: float = 0
    children: int = 0
    capital: float = 0


class ExternalBody(BaseModel):
    url: str = ""


class TestOllamaBody(BaseModel):
    url: str | None = None


class TestOpenRouterBody(BaseModel):
    api_key: str | None = None


# ── Health & Dashboard ──────────────────────────────────────────────────────

@app.get("/health")
async def health() -> dict:
    try:
        with db.connect() as con:
            con.execute("SELECT 1")
        db_ok = True
    except Exception:
        db_ok = False
    return {
        "status": "ok" if db_ok else "degraded",
        "app": config.APP_NAME,
        "version": config.APP_VERSION,
        "time": db.now_iso(),
    }


@app.get("/api/dashboard")
async def api_dashboard() -> dict:
    old_total = None
    laws_total = None
    old_error = ""
    try:
        cases = await legal._old_get("/cases/", {"limit": 1}, ttl=86400)
        old_total = cases.get("count")
    except legal.LegalError as exc:
        old_error = str(exc)
    try:
        laws = await legal._old_get("/laws/", {"limit": 1}, ttl=86400)
        laws_total = laws.get("count")
    except legal.LegalError:
        pass
    tax_status = await taxcalc.status()
    mods = await asyncio.to_thread(modules.list_modules)
    docker_ok, docker_err = await asyncio.to_thread(modules._docker_available)
    report_row = db.one("SELECT COUNT(*) AS n FROM reports")
    recent = db.query(
        "SELECT id, kind, target, risk_level, score, summary, created_at "
        "FROM reports ORDER BY id DESC LIMIT 6"
    )
    pub = settings.public()
    return {
        "app": config.APP_NAME,
        "version": config.APP_VERSION,
        "stats": {
            "cases_total": old_total,
            "laws_sections_total": laws_total,
            "reports_total": report_row["n"] if report_row else 0,
            "law_toc_count": legal.toc_count(),
            "modules_running": sum(1 for m in mods if m["status"] == "running"),
            "modules_total": len(mods),
        },
        "providers": {
            "openrouter_configured": bool(pub.get("openrouter_api_key_set")),
            "openrouter_model": pub.get("openrouter_model") or "",
            "ollama_configured": bool(pub.get("ollama_url")),
            "ollama_url": pub.get("ollama_url") or "",
            "ollama_model": pub.get("ollama_model") or "",
        },
        "services": {
            "kosit": einvoice.kosit_status(),
            "tax": tax_status,
            "docker": {"available": docker_ok, "error": docker_err},
            "web_built": (config.WEB_DIR / "index.html").exists(),
        },
        "recent_reports": recent,
        "modules": [
            {k: m[k] for k in ("id", "name", "category", "status", "url", "experimental")}
            for m in mods
        ],
        "old_error": old_error,
    }


# ── Rechtsdaten (Open Legal Data + gesetze-im-internet.de) ─────────────────

@app.get("/api/legal/cases/search")
async def api_cases_search(
    q: str = Query(""),
    court_jurisdiction: str = "",
    decision_type: str = "",
    cited_law_book: str = "",
    cited_law_section: str = "",
    start_date: str = "",
    end_date: str = "",
    page_size: int = 10,
) -> dict:
    if not q.strip():
        raise HTTPException(400, "Suchbegriff fehlt.")
    try:
        return await legal.search_cases(
            q,
            court_jurisdiction=court_jurisdiction,
            decision_type=decision_type,
            cited_law_book=cited_law_book,
            cited_law_section=cited_law_section,
            start_date=start_date,
            end_date=end_date,
            page_size=page_size,
        )
    except legal.LegalError as exc:
        raise HTTPException(502, str(exc)) from exc


@app.get("/api/legal/cases/{case_id}")
async def api_case_detail(case_id: int) -> dict:
    try:
        return await legal.get_case(case_id)
    except legal.LegalError as exc:
        raise HTTPException(502, str(exc)) from exc


@app.get("/api/legal/laws/search")
async def api_laws_search(q: str = Query(""), book_code: str = "", page_size: int = 10) -> dict:
    if not q.strip():
        raise HTTPException(400, "Suchbegriff fehlt.")
    try:
        return await legal.search_laws(q, book_code=book_code, page_size=page_size)
    except legal.LegalError as exc:
        raise HTTPException(502, str(exc)) from exc


@app.get("/api/legal/laws/{law_id}")
async def api_law_detail(law_id: int) -> dict:
    try:
        return await legal.get_law(law_id)
    except legal.LegalError as exc:
        raise HTTPException(502, str(exc)) from exc


@app.get("/api/legal/citations/validate")
async def api_citation_validate(citation: str = Query(""), type: str = "") -> dict:
    if not citation.strip():
        raise HTTPException(400, "Zitat fehlt.")
    try:
        return await legal.validate_citation(citation, type)
    except legal.LegalError as exc:
        raise HTTPException(502, str(exc)) from exc


@app.get("/api/legal/toc")
async def api_toc(q: str = "", limit: int = 60) -> dict:
    if legal.toc_count() == 0:
        await asyncio.to_thread(legal.ensure_toc)
    return legal.search_toc(q, limit)


@app.post("/api/legal/toc/refresh")
async def api_toc_refresh() -> dict:
    try:
        count = await asyncio.to_thread(legal.refresh_toc)
    except legal.LegalError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"count": count}


@app.get("/api/legal/toc/{slug}")
async def api_toc_law(slug: str, force: bool = False, section_query: str = "") -> dict:
    try:
        if section_query.strip():
            return await legal.search_in_toc_law(slug, section_query)
        return await legal.fetch_toc_law(slug, force=force)
    except legal.LegalError as exc:
        message = str(exc)
        status = 404 if "nicht im amtlichen" in message else 502
        raise HTTPException(status, message) from exc


# ── E-Rechnung ──────────────────────────────────────────────────────────────

@app.get("/api/einvoice/status")
async def api_einvoice_status() -> dict:
    return einvoice.kosit_status()


@app.post("/api/einvoice/validate")
async def api_einvoice_validate(file: UploadFile = File(...)) -> dict:
    data = await file.read()
    try:
        return await einvoice.validate_invoice(data, file.filename or "invoice.xml")
    except einvoice.EinvoiceError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/einvoice/reports/{report_id}")
async def api_einvoice_report(report_id: str):
    path = einvoice.report_path(report_id)
    if not path:
        raise HTTPException(404, "Prüfbericht nicht gefunden.")
    response = FileResponse(path, media_type="text/html; charset=utf-8")
    response.headers["Content-Security-Policy"] = (
        "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


# ── Steuer-Rechner (GETTSIM) ────────────────────────────────────────────────

@app.get("/api/tax/status")
async def api_tax_status() -> dict:
    return await taxcalc.status()


@app.post("/api/tax/calculate")
async def api_tax_calculate(body: TaxBody) -> dict:
    return await taxcalc.calculate(body.model_dump())


@app.post("/api/tax/refresh-status")
async def api_tax_refresh_status() -> dict:
    return await taxcalc.status(force=True)


# ── Prüfungen: Website & GitHub-Repo ───────────────────────────────────────

@app.post("/api/checks/website")
async def api_check_website(body: WebsiteCheckBody) -> dict:
    try:
        return await run_website_check(
            body.url,
            max_pages=body.max_pages,
            use_llm=body.use_llm,
            llm_provider=body.provider,
            llm_model=body.model,
        )
    except CheckError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(500, f"Website-Prüfung fehlgeschlagen: {exc}") from exc


@app.post("/api/checks/repo")
async def api_check_repo(body: RepoCheckBody) -> dict:
    try:
        return await run_repo_check(
            body.repo,
            use_llm=body.use_llm,
            include_website=body.include_website,
            llm_provider=body.provider,
            llm_model=body.model,
        )
    except CheckError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(500, f"Repository-Prüfung fehlgeschlagen: {exc}") from exc


@app.get("/api/checks/reports")
async def api_reports(kind: str = "", limit: int = 50) -> dict:
    limit = max(1, min(int(limit), 200))
    if kind:
        rows = db.query(
            "SELECT id, kind, target, risk_level, score, summary, created_at "
            "FROM reports WHERE kind = ? ORDER BY id DESC LIMIT ?",
            (kind, limit),
        )
    else:
        rows = db.query(
            "SELECT id, kind, target, risk_level, score, summary, created_at "
            "FROM reports ORDER BY id DESC LIMIT ?",
            (limit,),
        )
    return {"reports": rows}


@app.get("/api/checks/reports/{report_id}")
async def api_report_detail(report_id: int) -> dict:
    row = db.one("SELECT * FROM reports WHERE id = ?", (report_id,))
    if not row:
        raise HTTPException(404, "Bericht nicht gefunden.")
    return report_to_dict(row)


# ── Chat & Provider ─────────────────────────────────────────────────────────

@app.get("/api/chat/sessions")
async def api_chat_sessions() -> dict:
    return {"sessions": chat.list_sessions()}


@app.get("/api/chat/sessions/{session_id}")
async def api_chat_session(session_id: str) -> dict:
    data = chat.get_session(session_id)
    if not data:
        raise HTTPException(404, "Chat nicht gefunden.")
    return data


@app.delete("/api/chat/sessions/{session_id}")
async def api_chat_delete(session_id: str) -> dict:
    chat.delete_session(session_id)
    return {"ok": True}


@app.post("/api/chat")
async def api_chat(body: ChatBody) -> dict:
    try:
        return await chat.run_chat(
            body.message,
            session_id=body.session_id,
            provider=body.provider,
            model=body.model,
        )
    except chat.ChatError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/providers/status")
async def api_providers_status() -> dict:
    pub = settings.public()
    ollama: dict[str, Any] = {
        "configured": bool(pub.get("ollama_url")),
        "url": pub.get("ollama_url") or "",
        "model": pub.get("ollama_model") or "",
        "reachable": False,
        "models": [],
        "error": "",
    }
    if ollama["configured"]:
        try:
            ollama["models"] = await providers.ollama_models()
            ollama["reachable"] = True
        except providers.LLMError as exc:
            ollama["error"] = str(exc)
    return {
        "ollama": ollama,
        "openrouter": {
            "configured": bool(pub.get("openrouter_api_key_set")),
            "hint": pub.get("openrouter_api_key_hint") or "",
            "model": pub.get("openrouter_model") or "",
        },
    }


@app.get("/api/providers/models")
async def api_provider_models(provider: str = "openrouter") -> dict:
    provider = provider.lower()
    if provider == "ollama":
        try:
            return {"provider": "ollama", "models": await providers.ollama_models()}
        except providers.LLMError as exc:
            raise HTTPException(502, str(exc)) from exc
    if provider == "openrouter":
        try:
            models = await providers.openrouter_models()
        except providers.LLMError as exc:
            raise HTTPException(502, str(exc)) from exc
        return {"provider": "openrouter", "models": models}
    raise HTTPException(400, "Unbekannter Provider.")


# ── Einstellungen ───────────────────────────────────────────────────────────

@app.get("/api/settings")
async def api_settings_get() -> dict:
    return settings.public()


@app.put("/api/settings")
async def api_settings_put(payload: dict = Body(...)) -> dict:
    settings.set_many(payload or {})
    return settings.public()


@app.post("/api/settings/test-ollama")
async def api_settings_test_ollama(body: TestOllamaBody | None = None) -> dict:
    url = body.url if body and body.url else None
    try:
        models = await providers.ollama_models(url)
    except providers.LLMError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"ok": True, "models": models}


@app.post("/api/settings/test-openrouter")
async def api_settings_test_openrouter(body: TestOpenRouterBody | None = None) -> dict:
    key = body.api_key if body and body.api_key else None
    try:
        models = await providers.openrouter_models(key)
    except providers.LLMError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {
        "ok": True,
        "count": len(models),
        "free_count": sum(1 for m in models if m["free"]),
        "models": models[:30],
    }


# ── Optionale Module ────────────────────────────────────────────────────────

@app.get("/api/modules")
async def api_modules() -> dict:
    return {"modules": await asyncio.to_thread(modules.list_modules)}


@app.post("/api/modules/{mid}/install")
async def api_module_install(mid: str, payload: dict | None = Body(default=None)) -> dict:
    cfg = (payload or {}).get("config") or {}
    try:
        await asyncio.to_thread(modules.start_install, mid, cfg)
    except modules.ModuleError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True}


@app.get("/api/modules/{mid}/logs")
async def api_module_logs(mid: str) -> PlainTextResponse:
    try:
        text = await asyncio.to_thread(modules.module_logs, mid)
    except modules.ModuleError as exc:
        raise HTTPException(404, str(exc)) from exc
    return PlainTextResponse(text)


@app.put("/api/modules/{mid}/external")
async def api_module_external(mid: str, body: ExternalBody) -> dict:
    try:
        await asyncio.to_thread(modules.set_external, mid, body.url)
    except modules.ModuleError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True}


@app.post("/api/modules/{mid}/{action}")
async def api_module_action(mid: str, action: str) -> dict:
    if action not in ("start", "stop", "restart", "uninstall"):
        raise HTTPException(404, "Unbekannte Aktion.")
    try:
        status = await asyncio.to_thread(modules.module_action, mid, action)
    except modules.ModuleError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "status": status}


# ── Frontend (SPA) ──────────────────────────────────────────────────────────

@app.get("/{full_path:path}", include_in_schema=False)
async def spa(full_path: str):
    if full_path.startswith(("api/", "health")):
        raise HTTPException(404, "Nicht gefunden.")
    base = config.WEB_DIR.resolve()
    if full_path:
        target = (base / full_path).resolve()
        if target.is_file() and (base == target or base in target.parents):
            return FileResponse(target)
    index = base / "index.html"
    if index.exists():
        return FileResponse(index)
    return PlainTextResponse(
        "JuraValley: Frontend wurde nicht gebaut (web/dist fehlt).", status_code=200
    )
