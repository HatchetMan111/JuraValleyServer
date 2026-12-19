"""LLM-Provider: OpenRouter (Cloud, Key) und Ollama (LAN) über OpenAI-kompatible APIs."""
from __future__ import annotations

from typing import Any

import httpx

from . import config, settings


class LLMError(RuntimeError):
    pass


def _clean_url(url: str | None) -> str:
    return (url or "").strip().rstrip("/")


async def ollama_models(url: str | None = None) -> list[str]:
    base = _clean_url(url if url is not None else settings.get("ollama_url"))
    if not base:
        raise LLMError("Keine Ollama-URL konfiguriert.")
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            resp = await client.get(f"{base}/api/tags", headers={"User-Agent": config.USER_AGENT})
            resp.raise_for_status()
            data = resp.json()
    except Exception as exc:
        raise LLMError(f"Ollama nicht erreichbar ({base}): {exc}") from exc
    return [m.get("name") for m in data.get("models", []) if m.get("name")]


async def openrouter_models(api_key: str | None = None) -> list[dict]:
    key = (api_key if api_key is not None else settings.get_secret("openrouter_api_key")).strip()
    headers = {"Accept": "application/json", "User-Agent": config.USER_AGENT}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get("https://openrouter.ai/api/v1/models", headers=headers)
            resp.raise_for_status()
            data = resp.json()
    except Exception as exc:
        raise LLMError(f"OpenRouter-Modellliste nicht erreichbar: {exc}") from exc
    out: list[dict] = []
    for model in data.get("data", []):
        pricing = model.get("pricing") or {}
        try:
            prompt_price = float(pricing.get("prompt") or 0)
        except (TypeError, ValueError):
            prompt_price = 0.0
        out.append({
            "id": model.get("id"),
            "name": model.get("name") or model.get("id"),
            "context_length": model.get("context_length"),
            "free": prompt_price == 0.0,
            "prompt_price": prompt_price,
        })
    out.sort(key=lambda m: (not m["free"], m["id"] or ""))
    return out


def resolve_provider(provider: str = "", model: str = "") -> tuple[str, str]:
    provider = (provider or "").strip().lower()
    if provider in ("", "auto"):
        default_provider, default_model = settings.provider_defaults()
        return default_provider, (model or default_model)
    if provider == "openrouter":
        return "openrouter", (model or settings.get("openrouter_model") or "openai/gpt-4o-mini")
    if provider == "ollama":
        return "ollama", (model or settings.get("ollama_model") or "llama3.2:3b")
    raise LLMError(f"Unbekannter Provider: {provider}")


def _extract_message(data: dict) -> dict:
    choices = data.get("choices") or []
    if not choices:
        error = data.get("error")
        if error:
            msg = error.get("message") if isinstance(error, dict) else str(error)
            raise LLMError(f"LLM-Fehler: {msg}")
        raise LLMError("LLM-Antwort ohne choices.")
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, list):
        content = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part) for part in content
        )
    content = content or ""
    calls: list[dict[str, Any]] = []
    for call in message.get("tool_calls") or []:
        fn = call.get("function") or {}
        args = fn.get("arguments")
        if isinstance(args, str):
            try:
                args = __import__("json").loads(args) if args.strip() else {}
            except Exception:
                args = {"_raw": args}
        calls.append({
            "id": call.get("id") or f"call_{len(calls)}",
            "name": fn.get("name") or "",
            "arguments": args if isinstance(args, dict) else {},
        })
    return {"content": content, "tool_calls": calls}


async def chat_completion(
    provider: str,
    model: str,
    messages: list[dict],
    tools: list[dict] | None = None,
    timeout: int = 120,
) -> dict:
    provider = (provider or "").lower()
    if provider == "openrouter":
        key = settings.get_secret("openrouter_api_key")
        if not key:
            raise LLMError("Kein OpenRouter-API-Key hinterlegt (Einstellungen).")
        url = "https://openrouter.ai/api/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": config.USER_AGENT,
            "HTTP-Referer": "http://juravalley.local",
            "X-Title": "JuraValley",
        }
        payload: dict[str, Any] = {"model": model or "openai/gpt-4o-mini", "messages": messages}
    elif provider == "ollama":
        base = _clean_url(settings.get("ollama_url"))
        if not base:
            raise LLMError("Keine Ollama-URL konfiguriert (Einstellungen).")
        url = f"{base}/v1/chat/completions"
        headers = {"Content-Type": "application/json", "User-Agent": config.USER_AGENT}
        payload = {"model": model or settings.get("ollama_model") or "llama3.2:3b", "messages": messages}
    else:
        raise LLMError("Kein LLM-Provider konfiguriert.")

    async def _post(body: dict) -> httpx.Response:
        async with httpx.AsyncClient(timeout=timeout) as client:
            return await client.post(url, json=body, headers=headers)

    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    try:
        resp = await _post(payload)
        if resp.status_code == 400 and tools:
            text = resp.text.lower()
            if "tool" in text or "function" in text:
                payload.pop("tools", None)
                payload.pop("tool_choice", None)
                resp = await _post(payload)
    except httpx.TimeoutException as exc:
        raise LLMError(f"LLM-Zeitüberschreitung ({provider}).") from exc
    except httpx.HTTPError as exc:
        raise LLMError(f"LLM nicht erreichbar ({provider}): {exc}") from exc
    if resp.status_code >= 400:
        detail = ""
        try:
            data = resp.json()
            error = data.get("error")
            detail = error.get("message") if isinstance(error, dict) else str(error)
        except Exception:
            detail = resp.text
        raise LLMError(f"{provider} API-Fehler {resp.status_code}: {detail[:400]}")
    try:
        return _extract_message(resp.json())
    except LLMError:
        raise
    except Exception as exc:
        raise LLMError(f"LLM-Antwort nicht lesbar: {exc}") from exc
