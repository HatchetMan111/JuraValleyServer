import asyncio
import json

from app import chat, config, db, einvoice, legal, modules, taxcalc
from app.checks import finding, save_report


def test_health(client):
    res = client.get("/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["app"] == "JuraValley"


def test_dashboard(client, monkeypatch):
    async def fake_old(path, params=None, ttl=3600):
        if path == "/cases/":
            return {"count": 431843}
        return {"count": 240895}

    async def fake_tax():
        return {"available": False, "error": "nicht installiert"}

    monkeypatch.setattr(legal, "_old_get", fake_old)
    monkeypatch.setattr(taxcalc, "status", fake_tax)
    monkeypatch.setattr(modules, "_docker_available", lambda force=False: (False, "Docker fehlt"))
    res = client.get("/api/dashboard")
    assert res.status_code == 200
    data = res.json()
    assert data["stats"]["cases_total"] == 431843
    assert data["stats"]["laws_sections_total"] == 240895
    assert data["services"]["tax"]["available"] is False
    assert len(data["modules"]) == 4


def test_settings_masking_and_keep_secret(client):
    res = client.put("/api/settings", json={
        "openrouter_api_key": "sk-or-secret-123456",
        "openrouter_model": "openai/gpt-4o-mini",
        "ollama_url": " http://10.0.0.9:11434 ",
        "oldp_api_token": "oldp-token-abcd",
    })
    assert res.status_code == 200
    pub = res.json()
    assert pub["openrouter_api_key_set"] is True
    assert pub["openrouter_api_key_hint"].endswith("3456")
    assert "sk-or-secret" not in json.dumps(pub)
    assert pub["ollama_url"] == "http://10.0.0.9:11434"
    assert pub["oldp_api_token_set"] is True
    # Leeres Secret-Feld lässt gespeicherten Wert unverändert
    res2 = client.put("/api/settings", json={
        "openrouter_api_key": "",
        "openrouter_model": "google/gemini-flash",
    })
    assert res2.json()["openrouter_api_key_set"] is True
    assert res2.json()["openrouter_model"] == "google/gemini-flash"


def test_legal_cases_endpoints(client, monkeypatch):
    async def fake_search(q, **kwargs):
        return {"count": 1, "results": [{"id": 1, "court": "BGH", "snippets": ["Text"]}], "source": "openlegaldata"}

    async def fake_case(case_id):
        return {"id": case_id, "court": "BGH", "date": "2025-01-01", "content_text": "Urteil"}

    monkeypatch.setattr(legal, "search_cases", fake_search)
    monkeypatch.setattr(legal, "get_case", fake_case)
    res = client.get("/api/legal/cases/search", params={"q": "Mietminderung"})
    assert res.status_code == 200
    assert res.json()["count"] == 1
    assert client.get("/api/legal/cases/search", params={"q": "  "}).status_code == 400
    res = client.get("/api/legal/cases/1")
    assert res.status_code == 200
    assert res.json()["content_text"] == "Urteil"


def test_legal_error_maps_to_502(client, monkeypatch):
    async def boom(q, **kwargs):
        raise legal.LegalError("Rate-Limit erreicht")

    monkeypatch.setattr(legal, "search_cases", boom)
    res = client.get("/api/legal/cases/search", params={"q": "Test"})
    assert res.status_code == 502
    assert "Rate-Limit" in res.json()["detail"]


def test_toc_endpoints(client, monkeypatch):
    monkeypatch.setattr(legal, "toc_count", lambda: 2)
    monkeypatch.setattr(legal, "search_toc", lambda q="", limit=60: {
        "count": 2, "results": [{"slug": "bgb", "title": "Bürgerliches Gesetzbuch"}], "source": "gesetze-im-internet",
    })

    async def fake_law(slug, force=False):
        return {"slug": slug, "title": "BGB", "sections": [{"label": "§ 1", "title": "", "text": "Text"}]}

    monkeypatch.setattr(legal, "fetch_toc_law", fake_law)
    res = client.get("/api/legal/toc", params={"q": "bgb"})
    assert res.status_code == 200
    assert res.json()["results"][0]["slug"] == "bgb"
    res = client.get("/api/legal/toc/bgb")
    assert res.status_code == 200
    assert res.json()["slug"] == "bgb"


def test_einvoice_status_without_kosit(client):
    res = client.get("/api/einvoice/status")
    assert res.status_code == 200
    assert res.json()["ready"] is False
    res = client.post("/api/einvoice/validate", files={"file": ("rechnung.xml", b"<xml/>", "application/xml")})
    assert res.status_code == 400
    assert "KoSIT" in res.json()["detail"]


def test_parse_report_xml():
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rep:report xmlns:rep="http://www.xoev.de/de/validator/varl/1" valid="false">
      <rep:engine><rep:name>KoSIT Validator 1.6.3</rep:name></rep:engine>
      <rep:scenarioMatched><rep:scenario><rep:name>EN16931 XRechnung (UBL Invoice)</rep:name></rep:scenario></rep:scenarioMatched>
      <rep:validationStepResult id="val-xsd" valid="true"/>
      <rep:validationStepResult id="val-sch.1" valid="false">
        <rep:message id="m1" level="error" code="BR-05" xpathLocation="/Invoice">[BR-05] Waehrung fehlt</rep:message>
        <rep:message id="m2" level="warning" code="W-1">Warnung</rep:message>
        <rep:message id="m3" level="information" code="I-1">Hinweis</rep:message>
      </rep:validationStepResult>
    </rep:report>"""
    parsed = einvoice.parse_report(xml)
    assert parsed["valid"] is False
    assert parsed["engine"] == "KoSIT Validator 1.6.3"
    assert parsed["scenario"] == "EN16931 XRechnung (UBL Invoice)"
    assert len(parsed["errors"]) == 1 and parsed["errors"][0]["code"] == "BR-05"
    assert len(parsed["warnings"]) == 1
    assert len(parsed["infos"]) == 1
    assert parsed["steps"][0] == {"id": "val-xsd", "valid": True, "messages": 0}


def test_einvoice_report_path_validation(client):
    assert einvoice.report_path("../etc/passwd") is None
    res = client.get("/api/einvoice/reports/doesnotexist")
    assert res.status_code == 404


def test_tax_validation_without_venv(client):
    res = client.post("/api/tax/calculate", json={"year": 2025, "marital_status": "single", "gross1": 60000})
    assert res.status_code == 200
    assert res.json()["ok"] is False
    res = client.post("/api/tax/calculate", json={"year": 2025, "marital_status": "single", "gross1": -5})
    assert res.json()["ok"] is False
    res = client.post("/api/tax/calculate", json={"year": 2025, "marital_status": "unknown", "gross1": 1})
    assert res.json()["ok"] is False


def test_checks_endpoints_and_reports(client, monkeypatch):
    async def fake_website(url, **kwargs):
        return {"id": 99, "kind": "website", "target": url, "findings": []}

    monkeypatch.setattr("app.main.run_website_check", fake_website)
    res = client.post("/api/checks/website", json={"url": "https://example.de", "use_llm": False})
    assert res.status_code == 200
    assert res.json()["id"] == 99

    from app.checks.website import CheckError

    async def bad_website(url, **kwargs):
        raise CheckError("Website nicht erreichbar")

    monkeypatch.setattr("app.main.run_website_check", bad_website)
    res = client.post("/api/checks/website", json={"url": "https://example.de"})
    assert res.status_code == 400
    assert "nicht erreichbar" in res.json()["detail"]

    rid = save_report("website", "https://example.de", {
        "kind": "website",
        "findings": [finding("web-x", "high", "impressum", "Testfinding", "Detail")],
        "summary": "Test",
    })
    res = client.get("/api/checks/reports")
    assert res.status_code == 200
    assert res.json()["reports"][0]["id"] == rid
    res = client.get(f"/api/checks/reports/{rid}")
    assert res.status_code == 200
    assert res.json()["findings"][0]["title"] == "Testfinding"
    assert res.json()["risk_level"] == "hoch"
    assert client.get("/api/checks/reports/99999").status_code == 404


def test_chat_endpoint_with_fake_provider(client, monkeypatch):
    async def fake_llm(provider, model, messages, tools=None, timeout=120):
        if not any(m.get("role") == "tool" for m in messages):
            return {"content": "", "tool_calls": [
                {"id": "c1", "name": "search_cases", "arguments": {"query": "Mietminderung"}}
            ]}
        return {"content": "Es gibt Treffer (siehe Werkzeug). Keine Rechtsberatung.", "tool_calls": []}

    async def fake_search(q, **kwargs):
        return {"count": 1, "results": [{"id": 7, "court": "BGH", "date": "2025-01-01", "snippets": ["Mietminderung"]}], "source": "openlegaldata"}

    monkeypatch.setattr(chat.providers, "chat_completion", fake_llm)
    monkeypatch.setattr(legal, "search_cases", fake_search)
    res = client.post("/api/chat", json={"message": "Suche Mietminderung", "provider": "ollama", "model": "test"})
    assert res.status_code == 200
    data = res.json()
    assert "Treffer" in data["reply"]
    assert data["trace"][0]["tool"] == "search_cases"
    sid = data["session_id"]
    sessions = client.get("/api/chat/sessions").json()["sessions"]
    assert sessions[0]["id"] == sid
    detail = client.get(f"/api/chat/sessions/{sid}").json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    assert client.delete(f"/api/chat/sessions/{sid}").status_code == 200
    assert client.get(f"/api/chat/sessions/{sid}").status_code == 404


def test_chat_without_provider(client):
    res = client.post("/api/chat", json={"message": "Hallo"})
    assert res.status_code == 400
    assert "Kein LLM konfiguriert" in res.json()["detail"]


def test_provider_status_and_models(client, monkeypatch):
    async def fake_ollama(url=None):
        return ["llama3.2:3b", "qwen2.5:7b"]

    async def fake_or(key=None):
        return [{"id": "openai/gpt-4o-mini", "name": "GPT-4o mini", "free": False, "prompt_price": 0.1}]

    monkeypatch.setattr("app.main.providers.ollama_models", fake_ollama)
    monkeypatch.setattr("app.main.providers.openrouter_models", fake_or)
    client.put("/api/settings", json={"ollama_url": "http://10.0.0.9:11434"})
    status = client.get("/api/providers/status").json()
    assert status["ollama"]["reachable"] is True
    assert status["ollama"]["models"] == ["llama3.2:3b", "qwen2.5:7b"]
    assert client.get("/api/providers/models?provider=ollama").json()["models"][0] == "llama3.2:3b"
    assert client.get("/api/providers/models?provider=openrouter").json()["models"][0]["free"] is False
    assert client.get("/api/providers/models?provider=foo").status_code == 400


def test_module_endpoints(client, monkeypatch):
    monkeypatch.setattr(modules, "_docker_available", lambda force=False: (False, "Docker fehlt"))
    res = client.get("/api/modules")
    assert res.status_code == 200
    mods = {m["id"]: m for m in res.json()["modules"]}
    assert set(mods) == {"docuseal", "haben", "probo", "opencontracts"}
    assert mods["docuseal"]["status"] == "unavailable"
    assert mods["opencontracts"]["installable"] is False
    res = client.put("/api/modules/opencontracts/external", json={"url": "http://10.0.0.50:8000"})
    assert res.status_code == 200
    mods = {m["id"]: m for m in client.get("/api/modules").json()["modules"]}
    assert mods["opencontracts"]["status"] == "external"
    assert mods["opencontracts"]["url"] == "http://10.0.0.50:8000"
    assert client.put("/api/modules/opencontracts/external", json={"url": "ftp://x"}).status_code == 400
    res = client.post("/api/modules/opencontracts/install", json={"config": {}})
    assert res.status_code == 400
    res = client.post("/api/modules/docuseal/install", json={"config": {}})
    assert res.status_code == 400
    assert "Docker" in res.json()["detail"]


def test_tax_status_uses_metadata_and_does_not_cache_failures(monkeypatch, tmp_path):
    fake_py = tmp_path / "gettsim-python"
    fake_py.write_text(
        "#!/bin/sh\nprintf '%s\\n' '{\"version\": \"1.4.0\"}'\n", encoding="utf-8"
    )
    fake_py.chmod(0o755)
    monkeypatch.setattr(config, "GETTSIM_PY", str(fake_py))
    res = asyncio.run(taxcalc.status(force=True))
    assert res["available"] is True
    assert res["version"] == "1.4.0"
    assert db.cache_get("tax:status")["available"] is True

    bad_py = tmp_path / "broken-python"
    bad_py.write_text("#!/bin/sh\necho 'boom' >&2\nexit 1\n", encoding="utf-8")
    bad_py.chmod(0o755)
    monkeypatch.setattr(config, "GETTSIM_PY", str(bad_py))
    res2 = asyncio.run(taxcalc.status(force=True))
    assert res2["available"] is False
    assert "boom" in res2["error"]
    # Fehlschlag darf nicht 1 Stunde lang gecacht werden
    assert db.cache_get("tax:status") is None
