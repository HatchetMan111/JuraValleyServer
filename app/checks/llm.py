"""Optionale LLM-Bewertung für Prüfberichte (OpenRouter oder Ollama)."""
from __future__ import annotations

import json
import re

from .. import providers

SYSTEM_PROMPT = """Du bist ein vorsichtiger juristischer-technischer Analyst für JuraValley.
Du bewertest die Ergebnisse einer automatisierten Vorprüfung (Website oder GitHub-Repository) \
nach deutschem/EU-Recht (u. a. § 5 DDG Impressum, Art. 13 DSGVO, § 25 TDDDG Cookies, \
Open-Source-Lizenzen wie MIT/Apache/GPL/AGPL, Urheberrecht).
Regeln:
- Bewerte NUR anhand der gelieferten Daten; erfinde keine Fakten.
- Nenne Unsicherheiten und nenne klar, was eine anwaltliche Prüfung braucht.
- Keine Rechtsberatung; liefere eine kurze Einordnung, keine bindende Auskunft.
Antworte ausschließlich mit gültigem JSON in genau diesem Schema:
{"summary": "3-5 Sätze deutsch", "risk_level": "niedrig|mittel|hoch", "recommendations": ["...", "..."]}"""


def _parse_json(text: str) -> dict:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return value
    except Exception:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            value = json.loads(text[start:end + 1])
            if isinstance(value, dict):
                return value
        except Exception:
            pass
    return {}


async def assess(
    kind: str,
    target: str,
    evidence: dict,
    provider: str = "",
    model: str = "",
) -> dict:
    try:
        prov, mod = providers.resolve_provider(provider, model)
    except providers.LLMError as exc:
        return {"used": False, "provider": "", "model": "", "summary": "", "recommendations": [], "error": str(exc)}
    if not prov:
        return {
            "used": False,
            "provider": "",
            "model": "",
            "summary": "",
            "recommendations": [],
            "error": "Kein LLM konfiguriert (OpenRouter-Key oder Ollama-URL in den Einstellungen hinterlegen).",
        }
    payload = json.dumps(evidence, ensure_ascii=False)[:18000]
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Prüfart: {kind}\nZiel: {target}\nRohdaten:\n{payload}"},
    ]
    try:
        response = await providers.chat_completion(prov, mod, messages, timeout=90)
    except providers.LLMError as exc:
        return {"used": False, "provider": prov, "model": mod, "summary": "", "recommendations": [], "error": str(exc)}
    text = (response.get("content") or "").strip()
    parsed = _parse_json(text)
    summary = str(parsed.get("summary") or "").strip()
    if not summary:
        summary = re.sub(r"\s+", " ", text)[:1200]
    recs = parsed.get("recommendations")
    if not isinstance(recs, list):
        recs = []
    risk = str(parsed.get("risk_level") or "").strip().lower()
    return {
        "used": True,
        "provider": prov,
        "model": mod,
        "summary": summary[:2500],
        "recommendations": [str(x)[:400] for x in recs][:8],
        "risk_level": risk if risk in ("niedrig", "mittel", "hoch") else "",
        "error": "",
    }
