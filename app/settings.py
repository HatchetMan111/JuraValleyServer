"""Einstellungen: DB-Werte überschreiben ENV-Seeds, Secrets werden maskiert."""
from __future__ import annotations

import os

from . import db

ALLOWED = {
    "openrouter_api_key",
    "openrouter_model",
    "ollama_url",
    "ollama_model",
    "oldp_api_token",
    "github_token",
}

SECRETS = {"openrouter_api_key", "oldp_api_token", "github_token"}

ENV_MAP = {
    "openrouter_api_key": "OPENROUTER_API_KEY",
    "openrouter_model": "OPENROUTER_MODEL",
    "ollama_url": "OLLAMA_URL",
    "ollama_model": "OLLAMA_MODEL",
    "oldp_api_token": "OLDP_API_TOKEN",
    "github_token": "GITHUB_TOKEN",
}

DEFAULTS = {
    "openrouter_model": "",
    "ollama_url": "",
    "ollama_model": "llama3.2:3b",
}


def get(key: str, default: str = "") -> str:
    row = db.one("SELECT value FROM settings WHERE key = ?", (key,))
    if row is not None:
        return row["value"]
    env = os.environ.get(ENV_MAP.get(key, ""), "")
    if env:
        return env
    return DEFAULTS.get(key, default)


def get_secret(key: str) -> str:
    return get(key, "").strip()


def set_many(payload: dict) -> None:
    for key, value in payload.items():
        if key not in ALLOWED:
            continue
        if value is None:
            continue
        value = str(value)
        if key in SECRETS and value == "":
            # Leeres Secret-Feld bedeutet "unverändert lassen"
            continue
        if key == "ollama_url" or key == "openrouter_model" or key == "ollama_model":
            value = value.strip()
        db.execute(
            "INSERT INTO settings(key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (key, value, db.now_iso()),
        )


def public() -> dict:
    out: dict = {}
    for key in sorted(ALLOWED):
        raw = get(key, "")
        if key in SECRETS:
            out[key + "_set"] = bool(raw)
            out[key + "_hint"] = ("…" + raw[-4:]) if len(raw) >= 4 else ""
        else:
            out[key] = raw
    return out


def provider_defaults() -> tuple[str, str]:
    """(provider, model) für automatisierte Prüfungen."""
    if get_secret("openrouter_api_key"):
        return "openrouter", get("openrouter_model") or "openai/gpt-4o-mini"
    if get("ollama_url"):
        return "ollama", get("ollama_model") or "llama3.2:3b"
    return "", ""
