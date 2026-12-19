import pytest

from app import config, modules


def test_validate_domain():
    assert modules._validate_domain("Haben.Example.DE") == "haben.example.de"
    for bad in ("", "localhost", "https://haben.example.de", "haben example.de", "haben.example.de/pfad", "a.b"):
        with pytest.raises(modules.ModuleError):
            modules._validate_domain(bad)


def test_env_roundtrip_and_quoted_newlines(tmp_path):
    path = tmp_path / ".env"
    key = "-----BEGIN PRIVATE KEY-----\nABC\n-----END PRIVATE KEY-----\n"
    modules._write_env(path, {"PLAIN": "abc", "KEY": key}, quote_keys={"KEY"})
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert lines[0] == "PLAIN=abc"
    assert lines[1].startswith('KEY="-----BEGIN PRIVATE KEY-----\\nABC\\n-----END PRIVATE KEY-----\\n"')
    assert len(lines) == 2
    values = modules._read_env(path)
    assert values["PLAIN"] == "abc"
    assert values["KEY"].startswith("-----BEGIN PRIVATE KEY-----\\nABC")


def test_public_urls(monkeypatch):
    assert modules._public_url("docuseal", {}) == "http://10.0.0.5:3010"
    assert modules._public_url("probo", {}) == "http://10.0.0.5:8088"
    assert modules._public_url("haben", {"domain": "haben.example.de"}) == "https://haben.example.de"
    assert modules._public_url("opencontracts", {"external_url": "http://x:1"}) == "http://x:1"


def test_catalog_has_all_modules():
    ids = [m["id"] for m in modules.CATALOG]
    assert ids == ["docuseal", "haben", "probo", "opencontracts"]
    assert modules.CATALOG_BY_ID["haben"]["requires"]["domain"]
    assert modules.CATALOG_BY_ID["opencontracts"]["installable"] is False
    assert "POSTGRES_PASSWORD: ${DB_PASSWORD}" in modules.DOCUSEAL_COMPOSE
    assert "artifact.probo.inc/probo/probo:latest" in modules.PROBO_COMPOSE


def test_start_install_validation(monkeypatch):
    with pytest.raises(modules.ModuleError):
        modules.start_install("unknown", {})
    with pytest.raises(modules.ModuleError):
        modules.start_install("opencontracts", {})
    with pytest.raises(modules.ModuleError):
        modules.start_install("haben", {"domain": "ungueltig"})
    with pytest.raises(modules.ModuleError):
        modules.module_action("opencontracts", "start")


def test_external_url_and_list(monkeypatch):
    monkeypatch.setattr(modules, "_docker_available", lambda force=False: (False, "Docker fehlt"))
    modules.set_external("opencontracts", "http://10.0.0.50:8000")
    mods = {m["id"]: m for m in modules.list_modules()}
    assert mods["opencontracts"]["status"] == "external"
    assert mods["opencontracts"]["url"] == "http://10.0.0.50:8000"
    assert mods["docuseal"]["status"] == "unavailable"
    with pytest.raises(modules.ModuleError):
        modules.set_external("opencontracts", "ftp://foo")
    modules.set_external("opencontracts", "")
    mods = {m["id"]: m for m in modules.list_modules()}
    assert mods["opencontracts"]["status"] == "not_installed"


def test_logs_without_files(monkeypatch):
    text = modules.module_logs("docuseal")
    assert "Installations-Log" in text or "Noch keine Logs" in text
    with pytest.raises(modules.ModuleError):
        modules.module_logs("nope")
