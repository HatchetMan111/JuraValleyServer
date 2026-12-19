"""Optionale Docker-Module: DocuSeal, Haben, Probo, OpenContracts (extern)."""
from __future__ import annotations

import asyncio
import base64
import json
import re
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path

import httpx

from . import config, db


class ModuleError(RuntimeError):
    pass


CATALOG: list[dict] = [
    {
        "id": "docuseal",
        "name": "DocuSeal",
        "category": "E-Signatur",
        "description": "Open-Source-Alternative zu DocuSign: Dokumente ausfüllen, signieren und Formulare erstellen. Docker-Compose mit Postgres, Port 3010.",
        "source": "docusealco/docuseal",
        "guide": "https://github.com/docusealco/docuseal",
        "installable": True,
        "experimental": False,
        "port": 3010,
        "requires": {},
        "resource_hint": "ca. 512 MB RAM, 2 GB Disk",
    },
    {
        "id": "haben",
        "name": "Haben",
        "category": "Buchhaltung & Steuer",
        "description": "Selbst gehostete Buchhaltung (Beta): Rechnungen (ZUGFeRD/XRechnung), Belege, Bankabgleich, EÜR, UStVA/ELSTER, DATEV-Export. Braucht eine eigene Domain, die auf den Container zeigt, und Ports 80/443 (Caddy holt TLS-Zertifikat). Der Einrichtungscode steht danach im Log.",
        "source": "Speicherstadt/haben",
        "guide": "https://github.com/Speicherstadt/haben",
        "installable": True,
        "experimental": True,
        "port": 443,
        "requires": {
            "domain": {"label": "Domain (ohne https://)", "placeholder": "haben.example.de"},
        },
        "resource_hint": "ca. 1–2 GB RAM, 3 GB Disk",
    },
    {
        "id": "probo",
        "name": "Probo",
        "category": "GRC & Datenschutz",
        "description": "GRC-Plattform (MIT): Risiken, Controls, DPIA/ROPA, DSAR, Vendor-Risk, Audits. Experimentelles Docker-Modul mit vorgbautem Image (Probo + Postgres + SeaweedFS + Headless-Chrome), Port 8088.",
        "source": "getprobo/probo",
        "guide": "https://github.com/getprobo/probo",
        "installable": True,
        "experimental": True,
        "port": 8088,
        "requires": {},
        "resource_hint": "ca. 1,5–2,5 GB RAM, 4 GB Disk",
    },
    {
        "id": "opencontracts",
        "name": "OpenContracts",
        "category": "Vertragsanalyse & DMS",
        "description": "Dokumentenmanagement + Vertragsanalyse + KI-Agenten + MCP. Schwergewicht (Django/Postgres/Redis/Vektor/Embeddings, Build aus Quellcode, mind. 8 GB RAM) – bitte extern betreiben und hier nur die URL hinterlegen.",
        "source": "Open-Source-Legal/OpenContracts",
        "guide": "https://github.com/Open-Source-Legal/OpenContracts",
        "installable": False,
        "experimental": False,
        "port": 0,
        "requires": {},
        "resource_hint": "extern: ≥ 8 GB RAM",
    },
]

CATALOG_BY_ID = {entry["id"]: entry for entry in CATALOG}

DOCUSEAL_COMPOSE = """services:
  app:
    image: docuseal/docuseal:latest
    restart: unless-stopped
    depends_on:
      postgres:
        condition: service_healthy
    ports:
      - "3010:3000"
    volumes:
      - docuseal-data:/data/docuseal
    environment:
      DATABASE_URL: postgresql://docuseal:${DB_PASSWORD}@postgres:5432/docuseal
  postgres:
    image: postgres:17-alpine
    restart: unless-stopped
    environment:
      POSTGRES_USER: docuseal
      POSTGRES_PASSWORD: ${DB_PASSWORD}
      POSTGRES_DB: docuseal
    volumes:
      - pg-data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U docuseal"]
      interval: 5s
      timeout: 5s
      retries: 60
      start_period: 90s
volumes:
  docuseal-data:
  pg-data:
"""

PROBO_COMPOSE = """services:
  probo:
    image: artifact.probo.inc/probo/probo:latest
    restart: unless-stopped
    environment:
      PROBOD_ENCRYPTION_KEY: ${PROBOD_ENCRYPTION_KEY}
      PROBOD_AUTH_COOKIE_SECRET: ${PROBOD_AUTH_COOKIE_SECRET}
      PROBOD_AUTH_PASSWORD_PEPPER: ${PROBOD_AUTH_PASSWORD_PEPPER}
      PROBOD_TRUST_AUTH_TOKEN_SECRET: ${PROBOD_TRUST_AUTH_TOKEN_SECRET}
      PROBOD_OAUTH2_SERVER_SIGNING_KEY: ${PROBOD_OAUTH2_SERVER_SIGNING_KEY}
      PROBOD_BASE_URL: ${PROBOD_BASE_URL}
      PROBOD_API_ADDR: ${PROBOD_API_ADDR}
      PROBOD_API_CORS_ALLOWED_ORIGINS: ${PROBOD_API_CORS_ALLOWED_ORIGINS}
      PROBOD_AUTH_COOKIE_SECURE: "false"
      PROBOD_AUTH_COOKIE_DOMAIN: ${PROBOD_AUTH_COOKIE_DOMAIN}
      PROBOD_PG_ADDR: "postgres:5432"
      PROBOD_PG_USERNAME: "postgres"
      PROBOD_PG_PASSWORD: ${PROBOD_PG_PASSWORD}
      PROBOD_PG_DATABASE: "probod"
      PROBOD_PG_POOL_SIZE: "40"
      PROBOD_AWS_REGION: "us-east-1"
      PROBOD_AWS_BUCKET: "probod"
      PROBOD_AWS_ACCESS_KEY_ID: ${PROBOD_AWS_ACCESS_KEY_ID}
      PROBOD_AWS_SECRET_ACCESS_KEY: ${PROBOD_AWS_SECRET_ACCESS_KEY}
      PROBOD_AWS_ENDPOINT: "http://seaweedfs:8333"
      PROBOD_AWS_USE_PATH_STYLE: "true"
      PROBOD_METRICS_ADDR: "probo:8081"
      PROBOD_TRACING_ENABLED: "false"
      PROBOD_SMTP_ADDR: "localhost:25"
      PROBOD_SMTP_TLS_REQUIRED: "false"
      PROBOD_MAILER_SENDER_NAME: "Probo"
      PROBOD_MAILER_SENDER_EMAIL: "no-reply@juravalley.local"
      PROBOD_CHROME_DP_ADDR: "chrome:9222"
    ports:
      - "8088:8080"
    volumes:
      - probo-data:/data
    depends_on:
      postgres:
        condition: service_healthy
      seaweedfs:
        condition: service_started
      chrome:
        condition: service_started
  postgres:
    image: postgres:18
    restart: unless-stopped
    command: postgres -c "shared_buffers=256MB" -c "max_connections=100"
    environment:
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: ${PROBOD_PG_PASSWORD}
      POSTGRES_DB: probod
    volumes:
      - postgres-data:/var/lib/postgresql
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres"]
      interval: 5s
      timeout: 5s
      retries: 12
  seaweedfs:
    image: chrislusf/seaweedfs:latest
    restart: unless-stopped
    command: >
      server -s3 -s3.config=/etc/seaweedfs/s3.json -s3.port=8333
      -volume.max=100 -master.volumeSizeLimitMB=1024 -dir=/data
    volumes:
      - ./seaweedfs/s3.json:/etc/seaweedfs/s3.json:ro
      - seaweedfs-data:/data
  chrome:
    image: chromedp/headless-shell:latest
    restart: unless-stopped
    command:
      - "--headless"
      - "--disable-gpu"
      - "--disable-dev-shm-usage"
      - "--hide-scrollbars"
      - "--mute-audio"
      - "--no-default-browser-check"
      - "--no-first-run"
      - "--disable-background-networking"
      - "--disable-background-timer-throttling"
      - "--disable-extensions"
volumes:
  probo-data:
  postgres-data:
  seaweedfs-data:
"""

ALLOWED_DOMAIN = re.compile(
    r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"
)


def _module_dir(mid: str) -> Path:
    path = config.MODULES_DIR / mid
    path.mkdir(parents=True, exist_ok=True)
    return path


def _log(mid: str, text: str) -> None:
    try:
        path = _module_dir(mid) / "install.log"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"[{db.now_iso()}] {text.rstrip()}\n")
        if path.stat().st_size > 200_000:
            data = path.read_text(encoding="utf-8", errors="ignore")[-100_000:]
            path.write_text(data, encoding="utf-8")
    except Exception:
        pass


def _docker_available(force: bool = False) -> tuple[bool, str]:
    key = "modules:docker"
    if not force:
        cached = db.cache_get(key)
        if cached is not None:
            return bool(cached.get("available")), str(cached.get("error", ""))
    available = False
    error = ""
    if not shutil.which("docker"):
        error = "Docker ist nicht installiert."
    else:
        try:
            proc = subprocess.run(
                ["docker", "info"], capture_output=True, text=True, timeout=10
            )
            available = proc.returncode == 0
            if not available:
                error = (proc.stderr or proc.stdout or "Docker-Daemon nicht erreichbar.")[-300:]
        except Exception as exc:
            error = f"Docker nicht erreichbar: {exc}"
    db.cache_set(key, {"available": available, "error": error}, ttl=15)
    return available, error


def _state(mid: str) -> dict | None:
    row = db.one("SELECT * FROM module_state WHERE id = ?", (mid,))
    if not row:
        return None
    try:
        row["config"] = json.loads(row.get("config") or "{}")
    except Exception:
        row["config"] = {}
    return row


def _set_state(mid: str, status: str, message: str = "", url: str = "", config: dict | None = None) -> None:
    prev = _state(mid)
    merged = dict(prev.get("config") or {}) if prev else {}
    if config:
        for key, value in config.items():
            if value is None:
                merged.pop(key, None)
            else:
                merged[key] = value
    db.execute(
        "INSERT INTO module_state(id, status, message, url, config, updated_at) VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET status = excluded.status, message = excluded.message, "
        "url = excluded.url, config = excluded.config, updated_at = excluded.updated_at",
        (mid, status, message, url, json.dumps(merged, ensure_ascii=False), db.now_iso()),
    )


def _compose(mid: str, args: list[str], timeout: int = 300, quiet: bool = False) -> tuple[int, str]:
    directory = _module_dir(mid)
    if not (directory / "compose.yml").exists():
        raise ModuleError("Modul ist nicht installiert (compose.yml fehlt).")
    if not quiet:
        _log(mid, f"$ docker compose {' '.join(args)}")
    try:
        proc = subprocess.run(
            ["docker", "compose", *args],
            cwd=str(directory),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        out = f"Zeitlimit ({timeout}s) überschritten."
        if not quiet:
            _log(mid, out)
        return 124, out
    except Exception as exc:
        out = f"docker compose nicht ausführbar: {exc}"
        if not quiet:
            _log(mid, out)
        return 127, out
    out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    if not quiet:
        _log(mid, out[-3000:])
    return proc.returncode, out


def _read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _write_env(path: Path, values: dict[str, str], quote_keys: set[str] | None = None) -> None:
    quote_keys = quote_keys or set()
    lines = []
    for key, value in values.items():
        if key in quote_keys:
            escaped = value.replace('"', '\\"').replace("\r", "").replace("\n", "\\n")
            lines.append(f'{key}="{escaped}"')
        else:
            lines.append(f"{key}={value}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except Exception:
        pass


def _host() -> str:
    return config.public_host()


def _public_url(mid: str, cfg: dict) -> str:
    if mid == "docuseal":
        return f"http://{_host()}:3010"
    if mid == "probo":
        return f"http://{_host()}:8088"
    if mid == "haben" and cfg.get("domain"):
        return f"https://{cfg['domain']}"
    return cfg.get("external_url") or ""


async def _wait_http(url: str, timeout: int = 150) -> bool:
    deadline = time.monotonic() + timeout
    async with httpx.AsyncClient(timeout=5, follow_redirects=True) as client:
        while time.monotonic() < deadline:
            try:
                resp = await client.get(url)
                if resp.status_code < 500:
                    return True
            except Exception:
                pass
            await asyncio.sleep(3)
    return False


async def _install_docuseal() -> None:
    directory = _module_dir("docuseal")
    env_path = directory / ".env"
    env = _read_env(env_path)
    env.setdefault("DB_PASSWORD", secrets.token_hex(24))
    (directory / "compose.yml").write_text(DOCUSEAL_COMPOSE, encoding="utf-8")
    _write_env(env_path, env)
    _log("docuseal", "Starte DocuSeal (docker compose up -d) …")
    rc, out = await asyncio.to_thread(_compose, "docuseal", ["up", "-d"], 900)
    if rc != 0:
        raise ModuleError(f"docker compose up fehlgeschlagen (Exit {rc}): {out[-700:]}")
    if not await _wait_http("http://127.0.0.1:3010/", timeout=150):
        raise ModuleError(
            "DocuSeal-Container gestartet, aber Port 3010 antwortet nicht. Logs prüfen."
        )
    _set_state(
        "docuseal", "running", "DocuSeal läuft. Erster Account: Web-UI öffnen.",
        url=_public_url("docuseal", {}), config={"port": 3010},
    )


async def _install_haben(domain: str) -> None:
    directory = _module_dir("haben")
    compose_text = ""
    sources = []
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            resp = await client.get(
                "https://api.github.com/repos/Speicherstadt/haben/releases/latest",
                headers={"User-Agent": config.USER_AGENT, "Accept": "application/vnd.github+json"},
            )
            if resp.status_code == 200:
                tag = resp.json().get("tag_name")
                if tag:
                    sources.append(
                        f"https://raw.githubusercontent.com/Speicherstadt/haben/{tag}/deploy/compose.yml"
                    )
    except Exception:
        pass
    sources.append("https://raw.githubusercontent.com/Speicherstadt/haben/main/deploy/compose.yml")
    async with httpx.AsyncClient(timeout=20) as client:
        for url in sources:
            try:
                resp = await client.get(url, headers={"User-Agent": config.USER_AGENT})
                if resp.status_code == 200 and "services:" in resp.text:
                    compose_text = resp.text
                    break
            except Exception:
                continue
    if not compose_text:
        raise ModuleError("Haben-compose.yml konnte nicht von GitHub geladen werden.")
    (directory / "compose.yml").write_text(compose_text, encoding="utf-8")
    env_path = directory / ".env"
    env = _read_env(env_path)
    env["DOMAIN"] = domain
    env.setdefault("DB_PASSWORD", secrets.token_hex(24))
    env.setdefault("AUTH_SECRET", base64.b64encode(secrets.token_bytes(32)).decode())
    env.setdefault("ENCRYPTION_KEY", base64.b64encode(secrets.token_bytes(32)).decode())
    env.setdefault("RESTIC_PASSWORD", base64.b64encode(secrets.token_bytes(32)).decode())
    env.setdefault("ERIC_AUTO_INSTALL", "ja")
    env.pop("DATABASE_URL", None)
    env.pop("MIGRATION_DATABASE_URL", None)
    _write_env(env_path, env)
    _log("haben", "Lade Haben-Images und starte Container (kann dauern) …")
    rc, out = await asyncio.to_thread(_compose, "haben", ["pull"], 900)
    if rc != 0:
        _log("haben", f"Warnung: docker compose pull exit {rc}")
    rc, out = await asyncio.to_thread(_compose, "haben", ["up", "-d"], 900)
    if rc != 0:
        raise ModuleError(f"docker compose up fehlgeschlagen (Exit {rc}): {out[-700:]}")
    # Auf Startmeldung warten (bis 120s)
    listening = False
    for _ in range(24):
        rc, logs = await asyncio.to_thread(_compose, "haben", ["logs", "--tail", "120", "app"], 20, True)
        if "Listening" in logs or "Migrationen angewendet" in logs:
            listening = True
            break
        await asyncio.sleep(5)
    code_hint = ""
    for line in (logs or "").splitlines():
        if "Einrichtungscode" in line:
            code_hint = line.strip()[-160:]
            break
    message = "Haben läuft (Beta). Ersteinrichtung über die Web-UI; Einrichtungscode steht im Modul-Log."
    if code_hint:
        message = f"Haben läuft (Beta). {code_hint}"
    if not listening:
        message = "Haben-Container gestartet; Startmeldung noch nicht gesehen – bitte Logs prüfen."
    _set_state("haben", "running", message, url=f"https://{domain}", config={"domain": domain})


def _rsa_key() -> str:
    try:
        proc = subprocess.run(
            ["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048"],
            capture_output=True, text=True, timeout=30,
        )
        if proc.returncode == 0 and "BEGIN PRIVATE KEY" in proc.stdout:
            return proc.stdout
    except Exception:
        pass
    raise ModuleError("RSA-Schlüssel für Probo konnte nicht erzeugt werden (openssl fehlt?).")


async def _install_probo() -> None:
    directory = _module_dir("probo")
    env_path = directory / ".env"
    env = _read_env(env_path)
    host = _host()
    old_cookie = env.get("PROBOD_AUTH_COOKIE_SECRET", "")
    env.setdefault("PROBOD_ENCRYPTION_KEY", base64.b64encode(secrets.token_bytes(32)).decode())
    env.setdefault("PROBOD_AUTH_COOKIE_SECRET", secrets.token_hex(32))
    env.setdefault("PROBOD_AUTH_PASSWORD_PEPPER", secrets.token_hex(32))
    env.setdefault("PROBOD_TRUST_AUTH_TOKEN_SECRET", secrets.token_hex(32))
    if "PROBOD_OAUTH2_SERVER_SIGNING_KEY" not in env:
        key = _rsa_key()
        env["PROBOD_OAUTH2_SERVER_SIGNING_KEY"] = key
    env.setdefault("PROBOD_PG_PASSWORD", secrets.token_hex(24))
    env.setdefault("PROBOD_AWS_ACCESS_KEY_ID", "probod")
    env.setdefault("PROBOD_AWS_SECRET_ACCESS_KEY", secrets.token_hex(20))
    env["PROBOD_BASE_URL"] = f"http://{host}:8088"
    env["PROBOD_API_ADDR"] = ":8080"
    env["PROBOD_API_CORS_ALLOWED_ORIGINS"] = f"http://{host}:8088"
    env["PROBOD_AUTH_COOKIE_DOMAIN"] = host
    _write_env(env_path, env, quote_keys={"PROBOD_OAUTH2_SERVER_SIGNING_KEY"})
    s3dir = directory / "seaweedfs"
    s3dir.mkdir(exist_ok=True)
    s3_config = {
        "identities": [{
            "name": "probod",
            "credentials": [{
                "accessKey": env["PROBOD_AWS_ACCESS_KEY_ID"],
                "secretKey": env["PROBOD_AWS_SECRET_ACCESS_KEY"],
            }],
            "actions": ["Admin", "Read", "Write", "List", "Tagging", "Lock"],
        }]
    }
    (s3dir / "s3.json").write_text(json.dumps(s3_config, indent=2), encoding="utf-8")
    (directory / "compose.yml").write_text(PROBO_COMPOSE, encoding="utf-8")
    _log("probo", "Starte Probo (Image-Pull + Start kann einige Minuten dauern) …")
    rc, out = await asyncio.to_thread(_compose, "probo", ["up", "-d"], 1200)
    if rc != 0:
        raise ModuleError(f"docker compose up fehlgeschlagen (Exit {rc}): {out[-700:]}")
    if not await _wait_http(f"http://127.0.0.1:8088/", timeout=240):
        raise ModuleError("Probo-Container gestartet, aber Port 8088 antwortet nicht. Logs prüfen.")
    _set_state("probo", "running", "Probo läuft (experimentell).", url=_public_url("probo", {}), config={"port": 8088})


def _validate_domain(domain: str) -> str:
    domain = (domain or "").strip().lower()
    if not ALLOWED_DOMAIN.match(domain):
        raise ModuleError("Ungültige Domain (Beispiel: haben.example.de, ohne https:// und ohne Pfad).")
    return domain


def start_install(mid: str, cfg: dict | None = None) -> None:
    entry = CATALOG_BY_ID.get(mid)
    if not entry:
        raise ModuleError("Unbekanntes Modul.")
    if not entry["installable"]:
        raise ModuleError(
            "Dieses Modul ist nicht als Ein-Klick-Installation verfügbar. "
            "Bitte extern betreiben und in der Modul-Karte die URL hinterlegen."
        )
    cfg = dict(cfg or {})
    if "domain" in entry["requires"]:
        cfg["domain"] = _validate_domain(str(cfg.get("domain") or ""))
    if not shutil.which("docker"):
        raise ModuleError("Docker ist auf diesem Container nicht installiert.")
    state = _state(mid)
    if state and state.get("status") == "installing":
        raise ModuleError("Installation läuft bereits.")
    _set_state(mid, "installing", "Installation gestartet …", url="", config=cfg)
    _log(mid, "=== Installation gestartet ===")

    def runner() -> None:
        try:
            if mid == "docuseal":
                asyncio.run(_install_docuseal())
            elif mid == "haben":
                asyncio.run(_install_haben(cfg["domain"]))
            elif mid == "probo":
                asyncio.run(_install_probo())
            else:
                raise ModuleError("Keine Installationsroutine.")
            _log(mid, "=== Installation abgeschlossen ===")
        except Exception as exc:
            _log(mid, f"FEHLER: {type(exc).__name__}: {exc}")
            _set_state(mid, "error", f"{type(exc).__name__}: {exc}", url="")

    threading.Thread(target=runner, daemon=True, name=f"install-{mid}").start()


def module_action(mid: str, action: str) -> str:
    entry = CATALOG_BY_ID.get(mid)
    if not entry:
        raise ModuleError("Unbekanntes Modul.")
    if not entry["installable"]:
        raise ModuleError("Dieses Modul läuft nur extern.")
    state = _state(mid) or {}
    cfg = state.get("config") or {}
    if action == "uninstall":
        rc, out = _compose(mid, ["down"], 180)
        if rc != 0:
            raise ModuleError(f"docker compose down fehlgeschlagen: {out[-400:]}")
        _set_state(mid, "not_installed", "Container entfernt (Datenbände bleiben erhalten).", url="")
        return "not_installed"
    if action == "stop":
        rc, out = _compose(mid, ["stop"], 180)
        if rc != 0:
            raise ModuleError(f"docker compose stop fehlgeschlagen: {out[-400:]}")
        _set_state(mid, "stopped", "Modul gestoppt.", url="")
        return "stopped"
    if action in ("start", "restart"):
        args = ["restart"] if action == "restart" else ["up", "-d"]
        rc, out = _compose(mid, args, 300)
        if rc != 0:
            raise ModuleError(f"docker compose {args[0]} fehlgeschlagen: {out[-400:]}")
        _set_state(mid, "running", "Modul gestartet.", url=_public_url(mid, cfg))
        return "running"
    raise ModuleError("Unbekannte Aktion.")


def set_external(mid: str, url: str) -> None:
    if mid not in CATALOG_BY_ID:
        raise ModuleError("Unbekanntes Modul.")
    url = (url or "").strip()
    if url and not re.match(r"^https?://[^\s]+$", url):
        raise ModuleError("Bitte eine gültige http(s)-URL angeben oder leer lassen.")
    if url:
        _set_state(mid, "external", "Extern konfiguriert.", url=url, config={"external_url": url})
    else:
        _set_state(mid, "not_installed", "", url="", config={"external_url": None})


def module_logs(mid: str) -> str:
    if mid not in CATALOG_BY_ID:
        raise ModuleError("Unbekanntes Modul.")
    parts: list[str] = []
    log_path = _module_dir(mid) / "install.log"
    if log_path.exists():
        parts.append("=== Installations-Log ===\n" + log_path.read_text(encoding="utf-8", errors="ignore")[-12000:])
    compose_path = _module_dir(mid) / "compose.yml"
    if compose_path.exists() and shutil.which("docker"):
        try:
            rc, out = _compose(mid, ["logs", "--tail", "80", "--no-color"], 20, quiet=True)
            if out.strip():
                parts.append("=== Container-Logs (letzte 80 Zeilen) ===\n" + out[-12000:])
        except Exception:
            pass
    return "\n\n".join(parts) or "Noch keine Logs vorhanden."


def list_modules() -> list[dict]:
    docker_ok, docker_err = _docker_available()
    out: list[dict] = []
    for entry in CATALOG:
        mid = entry["id"]
        state = _state(mid) or {}
        cfg = dict(state.get("config") or {})
        status = state.get("status") or "not_installed"
        message = state.get("message") or ""
        url = state.get("url") or ""
        external_url = cfg.get("external_url") or ""
        compose_exists = (_module_dir(mid) / "compose.yml").exists()
        if entry["installable"]:
            if not docker_ok:
                if status != "installing":
                    status = "unavailable"
                    message = docker_err or "Docker nicht verfügbar."
                    url = ""
                if external_url:
                    status = "external"
                    url = external_url
                    message = "Extern konfiguriert (Docker lokal nicht verfügbar)."
            else:
                if status == "installing":
                    url = ""
                elif compose_exists:
                    running = False
                    if status != "error":
                        rc, ps_out = _compose(mid, ["ps", "--status", "running", "-q"], 15, quiet=True)
                        running = rc == 0 and bool([line for line in ps_out.splitlines() if line.strip()])
                        if running:
                            status = "running"
                            url = _public_url(mid, cfg)
                            if not message:
                                message = "Läuft."
                        elif status == "running":
                            status = "stopped"
                            message = "Container nicht aktiv."
                            url = ""
                    if status in ("not_installed", "stopped") and external_url:
                        status = "external"
                        url = external_url
                        message = "Extern konfiguriert."
                else:
                    if external_url:
                        status = "external"
                        url = external_url
                        message = "Extern konfiguriert."
                    elif status != "error":
                        status = "not_installed"
                        message = ""
                        url = ""
        else:
            if external_url:
                status = "external"
                url = external_url
                message = "Extern konfiguriert."
            else:
                status = "not_installed"
                url = ""
                message = "Nur extern/Anleitung verfügbar."
        out.append({
            **entry,
            "status": status,
            "message": message,
            "url": url,
            "external_url": external_url,
            "config": {k: v for k, v in cfg.items() if k != "external_url"},
            "docker_available": docker_ok,
        })
    return out
