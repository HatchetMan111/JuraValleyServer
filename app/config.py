"""Zentrale Konfiguration für JuraValley."""
from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "JuraValley"
APP_VERSION = "0.1.0"


def _env_path(name: str, default: str) -> Path:
    return Path(os.environ.get(name, default)).expanduser()


DATA_DIR = _env_path("JURAVALLEY_DATA_DIR", "/var/lib/juravalley")
KOSIT_DIR = _env_path("JURAVALLEY_KOSIT_DIR", "/opt/juravalley/kosit")
WEB_DIR = _env_path("JURAVALLEY_WEB_DIR", "/opt/juravalley/web/dist")
MODULES_DIR = _env_path("JURAVALLEY_MODULES_DIR", str(DATA_DIR / "modules"))
DB_PATH = _env_path("JURAVALLEY_DB", str(DATA_DIR / "juravalley.db"))
EINVOICE_DIR = DATA_DIR / "einvoice"
LAW_CACHE_DIR = DATA_DIR / "laws"
TMP_DIR = DATA_DIR / "tmp"
GETTSIM_PY = os.environ.get(
    "JURAVALLEY_GETTSIM_PY", "/opt/juravalley/gettsim-venv/bin/python"
)
PUBLIC_HOST = os.environ.get("JURAVALLEY_PUBLIC_HOST", "")
USER_AGENT = f"{APP_NAME}/{APP_VERSION} (+https://github.com/HatchetMan111/JuraValleyServer)"


def ensure_dirs() -> None:
    for p in (DATA_DIR, MODULES_DIR, EINVOICE_DIR, LAW_CACHE_DIR, TMP_DIR):
        p.mkdir(parents=True, exist_ok=True)


def public_host() -> str:
    """Host/IP des eigenen Dienstes für Links auf optionale Module."""
    if PUBLIC_HOST:
        return PUBLIC_HOST
    return "127.0.0.1"
