import asyncio
import json

import pytest

from app.checks import dedupe, finding, repo, score_findings, website


def _page(html, *, status=200, cookies=None, error="", url="", final_url=None):
    return {
        "url": url,
        "final_url": final_url or url,
        "status": status,
        "error": error,
        "html": html,
        "cookies": cookies or [],
        "headers": {},
    }


def test_scoring_and_dedupe():
    score, risk = score_findings([finding("a", "high", "x", "T", "D")])
    assert risk == "hoch" and score == 75
    score, risk = score_findings([finding("b", "medium", "x", "T", "D")])
    assert risk == "mittel" and score == 90
    score, risk = score_findings([finding("c", "info", "x", "T", "D")])
    assert risk == "niedrig" and score == 100
    items = dedupe([finding("a", "low", "x", "T", "D"), finding("a", "low", "x", "T", "D"), finding("b", "high", "x", "U", "D")])
    assert len(items) == 2 and items[0]["severity"] == "high"


def test_website_check_findings(monkeypatch):
    pages = {
        "https://example.de": _page(
            """<html><head><title>Testshop</title></head><body>
            <h1>Willkommen</h1><a href="/impressum">Impressum</a>
            <p>Jetzt kaufen – in den Warenkorb</p>
            <script src="https://www.googletagmanager.com/gtm.js"></script>
            </body></html>""",
            cookies=["_ga=GA1.2.3"],
            url="https://example.de",
        ),
        "https://example.de/impressum": _page(
            """<html><body><h1>Impressum</h1><p>Muster GmbH, Musterstraße 1, 12345 Berlin,
            info@example.de, Tel. 030 123456, HRB 12345, USt-IdNr. DE123456789,
            Verantwortlich i.S.d.P. § 18 MStV Max Muster</p></body></html>""",
            url="https://example.de/impressum",
        ),
    }

    async def fake_fetch(client, url):
        if url in pages:
            return dict(pages[url])
        return _page("", status=404, url=url)

    monkeypatch.setattr(website, "_fetch", fake_fetch)
    result = asyncio.run(website.run_website_check("https://example.de", max_pages=4, use_llm=False, save=False))
    ids = {f["id"] for f in result["findings"]}
    assert "web-tracker-google-tag-manager" in ids
    assert "web-tracking-cookies" in ids
    assert "web-consent-missing" in ids
    assert "web-datenschutz-missing" in ids
    assert "web-agb-missing" in ids
    assert "web-widerruf-missing" in ids
    assert "web-impressum-missing" not in ids
    assert "web-no-https" not in ids
    assert result["impressum"]["checks"]["email"] is True
    assert result["impressum"]["checks"]["register"] is True
    assert result["risk_level"] == "hoch"
    assert 0 <= result["score"] <= 100
    assert any(t["name"] == "Google Tag Manager" for t in result["trackers"])


def test_website_check_http_without_legal_pages(monkeypatch):
    async def fake_fetch(client, url):
        if url == "http://old.example":
            return _page("<html><body><p>Hallo Welt</p></body></html>", url=url)
        return _page("", status=404, url=url)

    monkeypatch.setattr(website, "_fetch", fake_fetch)
    result = asyncio.run(website.run_website_check("http://old.example", max_pages=2, use_llm=False, save=False))
    ids = {f["id"] for f in result["findings"]}
    assert "web-no-https" in ids
    assert "web-impressum-missing" in ids
    assert "web-datenschutz-missing" in ids
    assert result["llm"]["used"] is False


def test_website_check_unreachable(monkeypatch):
    async def fake_fetch(client, url):
        return _page("", status=0, error="connection refused", url=url)

    monkeypatch.setattr(website, "_fetch", fake_fetch)
    with pytest.raises(website.CheckError):
        asyncio.run(website.run_website_check("https://down.example", use_llm=False, save=False))


def test_normalize_url():
    assert website._normalize_url("example.de") == "https://example.de"
    assert website._normalize_url("http://example.de") == "http://example.de"
    with pytest.raises(website.CheckError):
        website._normalize_url("")
    with pytest.raises(website.CheckError):
        website._normalize_url("ftp://example.de")


@pytest.mark.parametrize("raw,expected", [
    ("MIT", "permissive"),
    ("Apache-2.0", "permissive"),
    ("BSD-3-Clause", "permissive"),
    ("MPL-2.0", "weak"),
    ("LGPL-3.0", "weak"),
    ("GPL-3.0", "strong"),
    ("AGPL-3.0", "agpl"),
    ("BUSL-1.1", "non_osi"),
    ("SSPL-1.0", "non_osi"),
    ("Elastic License 2.0", "non_osi"),
    ("", "unknown"),
    ("NOASSERTION", "unknown"),
    ("Proprietary", "unknown"),
    ("BSL-1.0", "permissive"),
])
def test_classify_license(raw, expected):
    assert repo.classify_license(raw) == expected


def test_parse_repo_input():
    assert repo.parse_repo_input("Speicherstadt/haben") == ("Speicherstadt", "haben")
    assert repo.parse_repo_input("https://github.com/Speicherstadt/haben.git") == ("Speicherstadt", "haben")
    assert repo.parse_repo_input("git@github.com:owner/repo.git") == ("owner", "repo")
    with pytest.raises(website.CheckError):
        repo.parse_repo_input("")
    with pytest.raises(website.CheckError):
        repo.parse_repo_input("nur-ein-name")


def test_parse_deps():
    files = {
        "package.json": json.dumps({
            "dependencies": {"react": "^19.0.0", "@scope/pkg": "1.0.0"},
            "devDependencies": {"vite": "^8.0.0"},
        }),
        "pyproject.toml": '[project]\ndependencies = ["requests>=2.0", "pandas; python_version >= \'3.12\'"]\n',
        "requirements.txt": "flask==3.0.0\n# comment\n-r other.txt\n",
        "composer.json": json.dumps({"require": {"php": "^8.2", "ext-json": "*", "monolog/monolog": "^3.0"}}),
        "Cargo.toml": '[package]\nname = "x"\n[dependencies]\nserde = "1.0"\n[dev-dependencies]\nfoo = "2"\n',
        "go.mod": "module example.com/x\n\nrequire github.com/gin-gonic/gin v1.10.0\n",
    }
    deps = repo._parse_deps(files)
    names = {(d["ecosystem"], d["name"], d["dev"]) for d in deps}
    assert ("npm", "react", False) in names
    assert ("npm", "@scope/pkg", False) in names
    assert ("npm", "vite", True) in names
    assert ("pypi", "requests", False) in names
    assert ("pypi", "pandas", False) in names
    assert ("pypi", "flask", False) in names
    assert ("packagist", "monolog/monolog", False) in names
    assert ("packagist", "php", False) not in names
    assert ("crates", "serde", False) in names
    assert ("go", "github.com/gin-gonic/gin", False) in names


def test_repo_check_agpl_secrets_and_deps(monkeypatch):
    meta = {
        "full_name": "owner/repo", "description": "Test", "html_url": "https://github.com/owner/repo",
        "homepage": "", "language": "Python", "stargazers_count": 5, "forks_count": 1,
        "open_issues_count": 0, "archived": False,
        "created_at": "2025-01-01T00:00:00Z", "updated_at": "2025-06-01T00:00:00Z",
        "pushed_at": "2025-06-01T00:00:00Z",
        "license": {"spdx_id": "AGPL-3.0", "name": "GNU Affero General Public License v3.0"},
        "default_branch": "main",
    }
    tree = {"tree": [
        {"path": "README.md", "type": "blob"},
        {"path": "LICENSE", "type": "blob"},
        {"path": ".env", "type": "blob"},
        {"path": "package.json", "type": "blob"},
    ], "truncated": False}
    files = {
        "README.md": "# Tool\nBeispiel: sk_live_1234567890abcdef\n",
        "LICENSE": "GNU AFFERO GENERAL PUBLIC LICENSE",
        "package.json": json.dumps({"dependencies": {"left-pad": "1.3.0"}}),
    }

    async def fake_gh(client, url, token):
        if "/git/trees/" in url:
            return tree
        return meta

    async def fake_fetch(client, owner, repo, branch, path, token):
        return files.get(path, "")

    async def fake_scan(deps):
        return [{"ecosystem": "npm", "name": "left-pad", "version": "1.3.0", "dev": False, "license": "AGPL-3.0", "license_class": "agpl"}]

    monkeypatch.setattr(repo, "_gh_get", fake_gh)
    monkeypatch.setattr(repo, "_fetch_text", fake_fetch)
    monkeypatch.setattr(repo, "_scan_dependencies", fake_scan)
    result = asyncio.run(repo.run_repo_check("owner/repo", use_llm=False, include_website=False, save=False))
    ids = {f["id"] for f in result["findings"]}
    assert "repo-license-agpl" in ids
    assert "repo-secret-files" in ids
    assert "repo-secret-pattern" in ids
    assert "repo-dep-agpl" in ids
    assert result["dependencies"]["counts"]["agpl"] == 1
    assert result["repo"]["license_spdx"] == "AGPL-3.0"
    assert result["risk_level"] == "hoch"
    assert any(".env" in ev for f in result["findings"] for ev in f["evidence"] if f["id"] == "repo-secret-files")


def test_repo_check_no_license(monkeypatch):
    meta = {
        "full_name": "owner/nolicense", "description": "", "html_url": "https://github.com/owner/nolicense",
        "homepage": "", "language": "JavaScript", "stargazers_count": 0, "forks_count": 0,
        "open_issues_count": 0, "archived": False,
        "created_at": "2025-01-01T00:00:00Z", "updated_at": "2025-01-01T00:00:00Z",
        "pushed_at": "2025-01-01T00:00:00Z", "license": None, "default_branch": "main",
    }
    tree = {"tree": [{"path": "README.md", "type": "blob"}], "truncated": False}

    async def fake_gh(client, url, token):
        return tree if "/git/trees/" in url else meta

    async def fake_fetch(client, owner, repo_name, branch, path, token):
        return "# Nur Code" if path == "README.md" else ""

    async def fake_scan(deps):
        return []

    monkeypatch.setattr(repo, "_gh_get", fake_gh)
    monkeypatch.setattr(repo, "_fetch_text", fake_fetch)
    monkeypatch.setattr(repo, "_scan_dependencies", fake_scan)
    result = asyncio.run(repo.run_repo_check("owner/nolicense", use_llm=False, include_website=False, save=False))
    ids = {f["id"] for f in result["findings"]}
    assert "repo-no-license" in ids
    assert result["risk_level"] == "hoch"
