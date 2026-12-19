"""GitHub-Repository-Vorprüfung: Lizenz, Abhängigkeiten, Secrets, Website-Bezug."""
from __future__ import annotations

import asyncio
import json
import re
from urllib.parse import quote

import httpx

from .. import config, db, settings
from . import dedupe, finding, save_report, score_findings
from . import llm as llm_mod
from .website import CheckError, run_website_check

PERMISSIVE_HINTS = (
    "MIT", "APACHE", "BSD", "ISC", "UNLICENSE", "CC0", "ZLIB", "ARTISTIC",
    "PYTHON", "POSTGRESQL", "BSL-1.0", "0BSD",
)

SECRET_PATTERNS = [
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"), "high", "Privater Schlüssel"),
    ("aws-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "high", "AWS Access Key"),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), "high", "GitHub-Token"),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"), "high", "Slack-Token"),
    ("stripe-live", re.compile(r"\bsk_live_[0-9A-Za-z]{16,}\b"), "high", "Stripe Live Key"),
    ("google-api", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"), "high", "Google API Key"),
    ("generic-secret", re.compile(
        r"(?i)\b(?:api[_-]?key|secret|password|passwd|token)\s*[:=]\s*['\"]([A-Za-z0-9_\-./+]{16,})['\"]"
    ), "medium", "Mögliches Secret"),
]

SENSITIVE_BASENAMES = {
    ".env", ".env.local", ".env.production", ".env.development",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "credentials.json",
}


def classify_license(raw: str) -> str:
    s = (raw or "").strip()
    if not s or s.upper() in ("NOASSERTION", "UNKNOWN", "NONE"):
        return "unknown"
    up = s.upper()
    if "AGPL" in up:
        return "agpl"
    if "LGPL" in up:
        return "weak"
    if "GPL" in up:
        return "strong"
    if any(k in up for k in ("MPL", "EPL", "EUPL", "CDDL")):
        return "weak"
    if any(k in up for k in (
        "BUSL", "SSPL", "ELASTIC LICENSE", "COMMONS CLAUSE", "POLYFORM",
        "NONCOMMERCIAL", "NON-COMMERCIAL", "CC-BY-NC", "SOURCE AVAILABLE",
    )):
        return "non_osi"
    if any(k in up for k in PERMISSIVE_HINTS):
        return "permissive"
    return "unknown"


def parse_repo_input(value: str) -> tuple[str, str]:
    s = (value or "").strip()
    if not s:
        raise CheckError("Kein Repository angegeben.")
    s = re.sub(r"^git@github\.com:", "github.com/", s)
    s = re.sub(r"^https?://", "", s)
    s = s.split("?")[0].rstrip("/")
    if s.lower().startswith("www."):
        s = s[4:]
    if s.lower().startswith("github.com/"):
        parts = s.split("/")
        if len(parts) < 3:
            raise CheckError("Bitte 'owner/repo' oder eine vollständige GitHub-URL angeben.")
        owner, repo = parts[1], parts[2]
    else:
        parts = s.split("/")
        if len(parts) < 2:
            raise CheckError("Bitte 'owner/repo' oder eine vollständige GitHub-URL angeben.")
        owner, repo = parts[0], parts[1]
    repo = re.sub(r"\.git$", "", repo)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", owner) or not re.fullmatch(r"[A-Za-z0-9_.-]+", repo):
        raise CheckError("Ungültiger Repository-Name.")
    return owner, repo


def _gh_headers(token: str) -> dict:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": config.USER_AGENT,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


async def _gh_get(client: httpx.AsyncClient, url: str, token: str) -> dict:
    resp = await client.get(url, headers=_gh_headers(token))
    if resp.status_code == 404:
        raise CheckError("GitHub-Repository nicht gefunden (oder privat ohne hinterlegtes Token).")
    if resp.status_code == 403 and resp.headers.get("x-ratelimit-remaining") == "0":
        raise CheckError("GitHub-API-Rate-Limit erreicht – GITHUB_TOKEN in den Einstellungen hinterlegen.")
    if resp.status_code >= 400:
        raise CheckError(f"GitHub-API-Fehler {resp.status_code}: {resp.text[:200]}")
    return resp.json()


async def _fetch_text(
    client: httpx.AsyncClient, owner: str, repo: str, branch: str, path: str, token: str
) -> str:
    try:
        if token:
            url = f"https://api.github.com/repos/{owner}/{repo}/contents/{quote(path)}"
            headers = _gh_headers(token)
            headers["Accept"] = "application/vnd.github.raw+json"
            resp = await client.get(url, headers=headers)
        else:
            url = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{path}"
            resp = await client.get(url, headers={"User-Agent": config.USER_AGENT})
        if resp.status_code != 200:
            return ""
        return resp.text[:200_000]
    except Exception:
        return ""


def _parse_deps(files: dict[str, str]) -> list[dict]:
    deps: list[dict] = []

    def add(ecosystem: str, name: str, version: str = "", dev: bool = False) -> None:
        name = (name or "").strip()
        if not name or len(deps) >= 120:
            return
        if name.startswith((".", "file:", "link:", "workspace:")) or "${" in name:
            return
        deps.append({
            "ecosystem": ecosystem,
            "name": name,
            "version": (version or "").strip()[:60],
            "dev": dev,
        })

    if "package.json" in files:
        try:
            pkg = json.loads(files["package.json"])
            for section, dev in (("dependencies", False), ("devDependencies", True)):
                for name, ver in (pkg.get(section) or {}).items():
                    add("npm", name, str(ver), dev)
        except Exception:
            pass
    if "pyproject.toml" in files:
        try:
            import tomllib  # Python 3.11+
            data = tomllib.loads(files["pyproject.toml"])
            for spec in ((data.get("project") or {}).get("dependencies") or []):
                name = re.split(r"[<>=!~;\[\(\s]", str(spec))[0]
                add("pypi", name, str(spec))
        except Exception:
            block = re.search(r"dependencies\s*=\s*\[(.*?)\]", files["pyproject.toml"], re.S)
            if block:
                for match in re.finditer(r"[\"']([^\"']+)[\"']", block.group(1)):
                    spec = match.group(1)
                    name = re.split(r"[<>=!~;\[\(\s]", spec)[0]
                    add("pypi", name, spec)
    for fname, content in files.items():
        if re.match(r"requirements.*\.txt$", fname, re.I):
            for line in content.splitlines():
                line = line.split("#", 1)[0].strip()
                if not line or line.startswith(("-", "git+", "http")):
                    continue
                name = re.split(r"[<>=!~;\[\(\s]", line)[0]
                add("pypi", name, line)
    if "Cargo.toml" in files:
        block = re.search(r"\[dependencies\](.*?)(?:\n\[|\Z)", files["Cargo.toml"], re.S)
        if block:
            for match in re.finditer(r"^([A-Za-z0-9_\-]+)\s*=", block.group(1), re.M):
                add("crates", match.group(1))
    if "composer.json" in files:
        try:
            data = json.loads(files["composer.json"])
            for name, ver in (data.get("require") or {}).items():
                if name == "php" or name.startswith("ext-"):
                    continue
                add("packagist", name, str(ver))
        except Exception:
            pass
    if "go.mod" in files:
        for match in re.finditer(
            r"^\s*(?:require\s+)?([A-Za-z0-9._\-]+\.[a-z]+/[^\s]+)\s+v[0-9]",
            files["go.mod"],
            re.M,
        ):
            add("go", match.group(1))

    seen: set[tuple[str, str, bool]] = set()
    unique: list[dict] = []
    for dep in deps:
        key = (dep["ecosystem"], dep["name"].lower(), dep["dev"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(dep)
    return unique


def _clean_pypi_license(info: dict) -> str:
    lic = str(info.get("license") or "").strip()
    if lic and len(lic) <= 60 and "\n" not in lic:
        return lic
    for classifier in info.get("classifiers") or []:
        if classifier.startswith("License ::"):
            return classifier.rsplit("::", 1)[-1].strip()
    return lic[:60] if lic else ""


async def _registry_license(
    client: httpx.AsyncClient, dep: dict, sem: asyncio.Semaphore
) -> str:
    eco = dep["ecosystem"]
    name = dep["name"]
    if eco == "go":
        return ""
    key = f"dep:{eco}:{name.lower()}"
    cached = db.cache_get(key)
    if cached is not None:
        return str(cached.get("license") or "")
    lic = ""
    async with sem:
        try:
            if eco == "npm":
                resp = await client.get(
                    f"https://registry.npmjs.org/{quote(name, safe='@/')}/latest",
                    headers={"User-Agent": config.USER_AGENT},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    raw = data.get("license") or data.get("licenses") or ""
                    if isinstance(raw, dict):
                        raw = raw.get("type") or ""
                    if isinstance(raw, list):
                        raw = ", ".join(
                            (x.get("type") if isinstance(x, dict) else str(x)) for x in raw
                        )
                    lic = str(raw)
            elif eco == "pypi":
                resp = await client.get(f"https://pypi.org/pypi/{quote(name)}/json")
                if resp.status_code == 200:
                    lic = _clean_pypi_license(resp.json().get("info") or {})
            elif eco == "crates":
                resp = await client.get(
                    f"https://crates.io/api/v1/crates/{quote(name)}",
                    headers={"User-Agent": config.USER_AGENT},
                )
                if resp.status_code == 200:
                    lic = str((resp.json().get("crate") or {}).get("license") or "")
            elif eco == "packagist":
                resp = await client.get(f"https://repo.packagist.org/p2/{name}.json")
                if resp.status_code == 200:
                    versions = list((resp.json().get("packages") or {}).values() or [[]])[0]
                    raw = (versions[0] or {}).get("license") if versions else ""
                    lic = ", ".join(raw) if isinstance(raw, list) else str(raw or "")
        except Exception:
            lic = ""
    db.cache_set(key, {"license": lic}, ttl=7 * 86400)
    return lic


async def _scan_dependencies(deps: list[dict]) -> list[dict]:
    if not deps:
        return []
    selected = deps[:40]
    sem = asyncio.Semaphore(6)
    async with httpx.AsyncClient(timeout=10) as client:
        async def one(dep: dict) -> dict:
            lic = await _registry_license(client, dep, sem)
            return {**dep, "license": lic, "license_class": classify_license(lic)}
        results = await asyncio.gather(*(one(dep) for dep in selected))
    return list(results)


def _mask(value: str) -> str:
    if len(value) <= 6:
        return value[:2] + "…"
    return value[:4] + "…" + value[-2:]


async def run_repo_check(
    repo_input: str,
    *,
    use_llm: bool = True,
    include_website: bool = True,
    llm_provider: str = "",
    llm_model: str = "",
    save: bool = True,
) -> dict:
    owner, repo = parse_repo_input(repo_input)
    token = settings.get_secret("github_token")
    async with httpx.AsyncClient(timeout=20) as client:
        meta = await _gh_get(client, f"https://api.github.com/repos/{owner}/{repo}", token)
        branch = meta.get("default_branch") or "main"
        tree_data = await _gh_get(
            client, f"https://api.github.com/repos/{owner}/{repo}/git/trees/{quote(branch)}?recursive=1", token
        )
        tree = tree_data.get("tree") or []
        tree_paths = [item.get("path", "") for item in tree if item.get("type") == "blob"]
        root_paths = [path for path in tree_paths if "/" not in path]

        readme_path = next((p for p in root_paths if re.match(r"^readme(\.|$)", p, re.I)), "")
        license_path = next((p for p in root_paths if re.match(r"^(licen[cs]e|copying)(\.|$)", p, re.I)), "")
        manifest_names = ("package.json", "pyproject.toml", "composer.json", "Cargo.toml", "go.mod")
        manifest_paths = [name for name in manifest_names if name in root_paths]
        manifest_paths += [
            p for p in root_paths if re.match(r"requirements.*\.txt$", p, re.I)
        ][:3]
        files: dict[str, str] = {}
        fetch_paths = []
        if readme_path:
            fetch_paths.append(readme_path)
        if license_path:
            fetch_paths.append(license_path)
        fetch_paths.extend(manifest_paths)
        for extra in root_paths:
            if len(fetch_paths) >= 12:
                break
            low = extra.lower()
            if extra in fetch_paths or low.startswith((".env", "license", "readme")):
                continue
            if low in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml",
                       "config.py", "config.js", "config.ts", ".npmrc", "dockerfile") or \
                    low.endswith((".example", ".sample", ".template")):
                if not any(k in low for k in ("example", "sample", "template")):
                    fetch_paths.append(extra)
        for path in fetch_paths:
            content = await _fetch_text(client, owner, repo, branch, path, token)
            if content:
                files[path] = content

    findings: list[dict] = []
    license_info = meta.get("license") or {}
    spdx = (license_info.get("spdx_id") or "").strip()
    license_name = (license_info.get("name") or "").strip()
    license_class = classify_license(spdx) if spdx else "unknown"
    readme_text = files.get(readme_path, "") if readme_path else ""
    license_text = files.get(license_path, "") if license_path else ""

    if not spdx and not license_path:
        if re.search(r"\b(MIT|Apache[- ]2\.0|GPL|AGPL|BSD|MPL)\b", readme_text):
            findings.append(finding(
                "repo-license-readme-only", "medium", "lizenz",
                "Lizenz nur in der README erwähnt – keine LICENSE-Datei",
                "Ohne eindeutige Lizenzdatei ist die Nutzungserlaubnis rechtlich unsicher (alle Rechte vorbehalten).",
                evidence=[readme_path] if readme_path else [],
                recommendation="Lizenzdatei (z. B. LICENSE) mit vollständigem Lizenztext hinzufügen und in GitHub hinterlegen.",
            ))
        else:
            findings.append(finding(
                "repo-no-license", "high", "lizenz",
                "Keine Lizenzdatei und keine SPDX-Kennung gefunden",
                "Ohne Lizenz bleibt das Werk „alle Rechte vorbehalten“: Nutzung, Weitergabe und Änderungen sind "
                "ohne ausdrückliche Erlaubnis rechtlich angreifbar.",
                evidence=[f"{owner}/{repo}"],
                recommendation="Open-Source-Lizenz wählen (z. B. MIT/Apache-2.0 oder bewusst GPL/AGPL) und LICENSE anlegen.",
                law="UrhG § 31, § 69c; Open-Source-Lizenz",
            ))
    elif license_class == "permissive":
        findings.append(finding(
            "repo-license-permissive", "info", "lizenz",
            f"Permissive Lizenz: {spdx or license_name or 'erkannt'}",
            "Weitgehend freie Nutzung, Änderung und Weitergabe erlaubt – Lizenz- und Copyright-Hinweis muss mitgeführt werden.",
            evidence=[license_path] if license_path else [spdx],
        ))
    elif license_class == "agpl":
        findings.append(finding(
            "repo-license-agpl", "medium", "lizenz",
            f"AGPL-Lizenz ({spdx or license_name}) – Netzwerk-Copyleft",
            "AGPL-3.0 verlangt: Werden Änderungen des Programms über ein Netzwerk angeboten (z. B. SaaS/Web-App), "
            "muss der Quellcode der Nutzer bereitgestellt werden (§ 13 AGPL). Auch kombinierte Werke können betroffen sein.",
            evidence=[license_path or spdx],
            recommendation="Prüfen, ob ein Netzwerkangebot im Sinne der AGPL vorliegt, und Quellcode-Bereitstellung sicherstellen.",
            law="§ 13 AGPL-3.0",
        ))
    elif license_class == "strong":
        findings.append(finding(
            "repo-license-gpl", "medium", "lizenz",
            f"GPL-Lizenz ({spdx or license_name}) – Copyleft",
            "Bearbeitungen/abgeleitete Werke dürfen nur unter GPL weitergegeben werden. Proprietäre Kombinationen "
            "sind regelmäßig problematisch; interne Nutzung ist meist unproblematisch.",
            evidence=[license_path or spdx],
            recommendation="Weitergabepflichten und Lizenzkompatibilität vor kommerzieller Nutzung prüfen.",
        ))
    elif license_class == "weak":
        findings.append(finding(
            "repo-license-weak", "low", "lizenz",
            f"Schwaches Copyleft ({spdx or license_name})",
            "Änderungen an der Bibliothek selbst müssen unter derselben Lizenz stehen; dynamische Einbindung ist meist möglich.",
            evidence=[license_path or spdx],
            recommendation="Lizenzpflichten (Hinweise, Quellcode der Änderungen) prüfen.",
        ))
    elif license_class == "non_osi":
        findings.append(finding(
            "repo-license-non-osi", "high", "lizenz",
            f"Quelloffene, aber keine OSI-Open-Source-Lizenz: {spdx or license_name}",
            "Lizenzen wie BUSL, SSPL, Elastic License oder Non-Commercial schränken kommerzielle Nutzung/Angebote ein "
            "und gelten nicht als Open Source im Sinne der OSI.",
            evidence=[license_path or spdx],
            recommendation="Nutzungsbedingungen genau prüfen oder auf eine OSI-Lizenz wechseln.",
        ))
    else:
        detail = "Lizenz vorhanden, aber nicht eindeutig klassifizierbar (bitte manuell prüfen)."
        if not license_text:
            detail = "GitHub konnte die Lizenz nicht erkennen; es existiert eine Lizenz-/Copying-Datei, die manuell geprüft werden sollte."
        findings.append(finding(
            "repo-license-unclear", "medium", "lizenz",
            f"Lizenz unklar ({spdx or 'keine SPDX-Angabe'})",
            detail,
            evidence=[license_path] if license_path else ([spdx] if spdx else []),
            recommendation="Lizenzdatei prüfen/ergänzen und GitHub-Lizenzzuordnung korrigieren.",
        ))

    if meta.get("archived"):
        findings.append(finding(
            "repo-archived", "info", "allgemein",
            "Repository ist archiviert",
            "Das Projekt ist read-only/archiviert – Sicherheits- und Rechtsupdates sind unwahrscheinlich.",
            evidence=[meta.get("html_url", "")],
        ))

    # ── Verdächtige Dateien / Secrets ───────────────────────────────────────
    sensitive: list[str] = []
    fixtures: list[str] = []
    for path in tree_paths:
        base = path.rsplit("/", 1)[-1].lower()
        if (path.count("/") == 0 and base in SENSITIVE_BASENAMES) or base.endswith((".pem", ".p12", ".pfx")):
            low = path.lower()
            if any(k in low for k in ("test", "fixture", "example", "sample", "mock", "demo")):
                fixtures.append(path)
            else:
                sensitive.append(path)
    if sensitive:
        findings.append(finding(
            "repo-secret-files", "high", "secrets",
            "Potenziell vertrauliche Dateien im Repository",
            "Im Repository liegen nach Dateinamen möglicherweise Geheimnisse (z. B. .env oder Schlüsseldateien). "
            "Auch ältere Commits können die Daten noch enthalten.",
            evidence=sensitive[:8],
            recommendation="Dateien entfernen, Secrets rotieren und ggf. Git-Historie bereinigen.",
        ))
    if fixtures:
        findings.append(finding(
            "repo-key-fixtures", "info", "secrets",
            "Schlüssel-/Zertifikatsdateien in Testpfaden gefunden",
            "Die Dateien liegen in Test-/Fixture-Pfaden und sind wahrscheinlich Testdaten. Bitte sicherstellen, "
            "dass es sich nicht um echte Schlüssel handelt.",
            evidence=fixtures[:6],
        ))

    scanned_hits: list[dict] = []
    for path, content in files.items():
        low = path.lower()
        if "example" in low or "sample" in low or "template" in low:
            continue
        for sid, pattern, severity, label in SECRET_PATTERNS:
            match = pattern.search(content)
            if not match:
                continue
            raw = match.group(1) if match.groups() else match.group(0)
            scanned_hits.append({
                "id": sid, "severity": severity, "label": label,
                "path": path, "masked": _mask(raw),
            })
    if scanned_hits:
        seen_ids: set[tuple[str, str]] = set()
        for hit in scanned_hits:
            key = (hit["id"], hit["path"])
            if key in seen_ids:
                continue
            seen_ids.add(key)
            findings.append(finding(
                "repo-secret-pattern", "high" if hit["severity"] == "high" else "medium", "secrets",
                f"Mögliches Secret in {hit['path']}: {hit['label']}",
                f"Ein Muster für „{hit['label']}“ wurde gefunden (maskiert: {hit['masked']}). "
                "Falls es sich um einen echten Schlüssel handelt: sofort rotieren und aus dem Repository entfernen.",
                evidence=[f"{hit['path']} :: {hit['masked']}"],
                recommendation="Wert prüfen, ggf. rotieren und künftig Secrets nur per Umgebungsvariablen/Secret-Store verwalten.",
            ))

    # ── Abhängigkeiten ──────────────────────────────────────────────────────
    deps = _parse_deps(files)
    dep_results = await _scan_dependencies(deps)
    counts = {"permissive": 0, "weak": 0, "strong": 0, "agpl": 0, "non_osi": 0, "unknown": 0}
    for dep in dep_results:
        counts[dep["license_class"]] = counts.get(dep["license_class"], 0) + 1
    flagged = {
        "non_osi": [d for d in dep_results if d["license_class"] == "non_osi"],
        "agpl": [d for d in dep_results if d["license_class"] == "agpl"],
        "strong": [d for d in dep_results if d["license_class"] == "strong"],
        "unknown": [d for d in dep_results if d["license_class"] == "unknown"],
    }
    if flagged["non_osi"]:
        names = ", ".join(f"{d['name']} ({d['license']})" for d in flagged["non_osi"][:8])
        findings.append(finding(
            "repo-dep-non-osi", "high", "abhaengigkeiten",
            "Abhängigkeit mit Nicht-Open-Source-Lizenz erkannt",
            "Direkte Abhängigkeiten mit eingeschränkter Lizenz (z. B. BUSL/SSPL/Non-Commercial): Nutzungsbedingungen prüfen.",
            evidence=[names],
            recommendation="Abhängigkeit ersetzen oder Lizenzbedingungen für das eigene Nutzungsszenario klären.",
        ))
    if flagged["agpl"]:
        names = ", ".join(f"{d['name']} ({d['license']})" for d in flagged["agpl"][:8])
        findings.append(finding(
            "repo-dep-agpl", "medium", "abhaengigkeiten",
            "Abhängigkeit unter AGPL erkannt",
            "Bei AGPL-Abhängigkeiten können Netzwerk-Copyleft-Pflichten auf das Gesamtwerk ausstrahlen – Lizenzkompatibilität prüfen.",
            evidence=[names],
            recommendation="Rechtsprüfung zur AGPL-Einbindung; ggf. Alternative unter permissiver Lizenz wählen.",
        ))
    if flagged["strong"]:
        names = ", ".join(f"{d['name']} ({d['license']})" for d in flagged["strong"][:8])
        findings.append(finding(
            "repo-dep-gpl", "medium", "abhaengigkeiten",
            "Abhängigkeit unter GPL erkannt",
            "GPL-Abhängigkeiten können bei Weitergabe Pflichten für das Gesamtwerk auslösen (Copyleft) – Kompatibilität prüfen.",
            evidence=[names],
            recommendation="Lizenzkompatibilität prüfen oder permissive Alternative wählen.",
        ))
    if flagged["unknown"]:
        names = ", ".join(d["name"] for d in flagged["unknown"][:10])
        findings.append(finding(
            "repo-dep-unknown-license", "low", "abhaengigkeiten",
            "Lizenz einiger Abhängigkeiten nicht ermittelbar",
            "Für manche direkte Abhängigkeiten konnte keine Lizenz aus der Registry gelesen werden; "
            "das kann OK sein (z. B. Go-Module) oder manuelle Prüfung erfordern.",
            evidence=[names],
            recommendation="Lizenzen der aufgelisteten Abhängigkeiten bei Bedarf manuell prüfen.",
        ))
    if dep_results and not any(flagged[k] for k in ("non_osi", "agpl", "strong")):
        findings.append(finding(
            "repo-dep-permissive", "info", "abhaengigkeiten",
            "Direkte Abhängigkeiten ohne erkanntes Copyleft",
            f"{len(dep_results)} direkte Abhängigkeiten geprüft; {counts['permissive']} permissiv, "
            f"{counts['unknown']} unklar. Kein AGPL/GPL-/Nicht-OSS-Fund.",
        ))

    # ── Website-Bezug ──────────────────────────────────────────────────────
    homepage = str(meta.get("homepage") or "").strip()
    website_info: dict | None = None
    website_findings: list[dict] = []
    if include_website and homepage.lower().startswith(("http://", "https://")):
        try:
            web = await run_website_check(
                homepage, max_pages=4, use_llm=False, save=False
            )
            website_info = {
                "url": web["url"],
                "score": web.get("score"),
                "risk_level": web.get("risk_level"),
                "findings": len(web["findings"]),
                "summary": web.get("summary", ""),
            }
            website_findings = web["findings"]
            findings.extend(website_findings)
        except CheckError as exc:
            website_info = {"url": homepage, "error": str(exc)}
        except Exception as exc:
            website_info = {"url": homepage, "error": f"Website-Prüfung fehlgeschlagen: {exc}"}

    findings = dedupe(findings)

    meta_summary = {
        "full_name": meta.get("full_name"),
        "description": meta.get("description"),
        "html_url": meta.get("html_url"),
        "homepage": homepage,
        "language": meta.get("language"),
        "stars": meta.get("stargazers_count"),
        "forks": meta.get("forks_count"),
        "open_issues": meta.get("open_issues_count"),
        "archived": bool(meta.get("archived")),
        "created_at": meta.get("created_at"),
        "updated_at": meta.get("updated_at"),
        "pushed_at": meta.get("pushed_at"),
        "license_spdx": spdx,
        "license_name": license_name,
        "license_class": license_class,
        "default_branch": branch,
        "file_count": len(tree_paths),
        "tree_truncated": bool(tree_data.get("truncated")),
    }
    evidence = {
        "repo": meta_summary,
        "findings": [{"id": f["id"], "severity": f["severity"], "title": f["title"]} for f in findings],
        "dependency_counts": counts,
        "dependency_flagged": {k: [d["name"] for d in v[:10]] for k, v in flagged.items()},
        "website": website_info,
    }
    llm_result = {"used": False, "summary": "", "recommendations": [], "error": "LLM-Prüfung deaktiviert."}
    if use_llm:
        llm_result = await llm_mod.assess(
            "github-repository", f"{owner}/{repo}", evidence, llm_provider, llm_model
        )

    high = sum(1 for f in findings if f["severity"] == "high")
    medium = sum(1 for f in findings if f["severity"] == "medium")
    low = sum(1 for f in findings if f["severity"] == "low")
    score, risk = score_findings(findings)
    summary = (
        f"Repository-Vorprüfung {owner}/{repo}: Lizenz {spdx or 'nicht erkannt'}, "
        f"{high} hohe, {medium} mittlere, {low} niedrige Auffälligkeit(en)."
    )
    data = {
        "kind": "repo",
        "target": f"{owner}/{repo}",
        "checked_at": db.now_iso(),
        "score": score,
        "risk_level": risk,
        "method": "GitHub-API + Registry-Lizenzabfrage + statische HTML-Analyse der Homepage (Heuristiken)",
        "repo": meta_summary,
        "license": {
            "spdx": spdx,
            "name": license_name,
            "class": license_class,
            "license_file": license_path,
            "readme": readme_path,
        },
        "dependencies": {
            "counts": counts,
            "resolved": [{
                "ecosystem": d["ecosystem"], "name": d["name"], "version": d["version"],
                "dev": d["dev"], "license": d["license"], "license_class": d["license_class"],
            } for d in dep_results],
            "manifests": [m for m in manifest_paths if m in files],
            "total_parsed": len(deps),
        },
        "website": website_info,
        "findings": findings,
        "llm": llm_result,
        "summary": summary,
        "disclaimer": (
            "Automatisierte Vorprüfung – keine Rechtsberatung. Lizenzangaben stammen aus Registries/GitHub "
            "und können unvollständig sein; Secrets-Scans sind Heuristiken."
        ),
    }
    if save:
        data["id"] = save_report("repo", f"{owner}/{repo}", data)
    return data
