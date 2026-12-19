"""Steuer-Rechner: ruft den GETTSIM-Worker im separaten venv auf."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from . import config, db

WORKER = Path(__file__).with_name("gettsim_worker.py")
STATUS_TTL = 3600


async def status(force: bool = False) -> dict:
    key = "tax:status"
    if not force:
        cached = db.cache_get(key)
        if cached is not None:
            return cached
    py = config.GETTSIM_PY
    result: dict
    if not os.path.exists(py):
        result = {
            "available": False,
            "error": "GETTSIM-Venv nicht gefunden. Der Installer installiert es nach /opt/juravalley/gettsim-venv.",
            "python": py,
        }
    else:
        try:
            # Nur Paket-Metadaten lesen – der echte GETTSIM-Import (JAX/Pandas) dauert
            # unter Last deutlich länger und wird erst bei der Berechnung ausgeführt.
            proc = await asyncio.create_subprocess_exec(
                py,
                "-c",
                "import importlib.metadata, json; print(json.dumps({'version': importlib.metadata.version('gettsim')}))",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=30)
            if proc.returncode == 0:
                info = json.loads(stdout.decode("utf-8", errors="replace").strip().splitlines()[-1])
                result = {
                    "available": True,
                    "version": info.get("version", "unbekannt"),
                    "python": py,
                    "error": "",
                }
            else:
                result = {
                    "available": False,
                    "error": stderr.decode("utf-8", errors="replace")[-400:].strip()
                    or "GETTSIM-Import fehlgeschlagen.",
                    "python": py,
                }
        except asyncio.TimeoutError:
            result = {"available": False, "error": "GETTSIM-Statusabfrage hat das Zeitlimit überschritten.", "python": py}
        except Exception as exc:
            result = {"available": False, "error": f"GETTSIM-Start fehlgeschlagen: {exc or type(exc).__name__}", "python": py}
    # Fehlschläge (z. B. kurzzeitige Lastspitzen) NICHT cachen, damit ein erneuter
    # Aufruf sofort wieder prüft; nur erfolgreiche Ergebnisse werden gecacht.
    if result.get("available"):
        db.cache_set(key, result, ttl=STATUS_TTL)
    else:
        db.execute("DELETE FROM cache WHERE key = ?", (key,))
    return result


async def calculate(payload: dict) -> dict:
    try:
        year = int(payload.get("year") or 2025)
        marital_status = str(payload.get("marital_status") or "single")
        if marital_status not in ("single", "married"):
            raise ValueError("marital_status muss 'single' oder 'married' sein.")
        gross1 = float(payload.get("gross1") if payload.get("gross1") not in (None, "") else 0)
        gross2 = float(payload.get("gross2") if payload.get("gross2") not in (None, "") else 0)
        children = int(payload.get("children") or 0)
        capital = float(payload.get("capital") if payload.get("capital") not in (None, "") else 0)
    except (TypeError, ValueError) as exc:
        return {"ok": False, "error": f"Ungültige Eingaben: {exc}"}
    if gross1 < 0 or gross2 < 0 or capital < 0:
        return {"ok": False, "error": "Beträge dürfen nicht negativ sein."}
    if gross1 > 10_000_000 or gross2 > 10_000_000:
        return {"ok": False, "error": "Betrag zu groß (max. 10 Mio. €)."}
    if children < 0 or children > 4:
        return {"ok": False, "error": "Kinderzahl zwischen 0 und 4."}
    if not 2000 <= year <= 2100:
        return {"ok": False, "error": "Ungültiges Steuerjahr."}
    if not os.path.exists(config.GETTSIM_PY):
        return {"ok": False, "error": "GETTSIM ist nicht installiert."}
    job = {
        "year": year,
        "marital_status": marital_status,
        "gross1": gross1,
        "gross2": gross2 if marital_status == "married" else 0.0,
        "children": children,
        "capital": capital,
    }
    try:
        proc = await asyncio.create_subprocess_exec(
            config.GETTSIM_PY,
            str(WORKER),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(json.dumps(job).encode("utf-8")), timeout=180
        )
    except asyncio.TimeoutError:
        return {"ok": False, "error": "GETTSIM-Berechnung hat das Zeitlimit (180 s) überschritten."}
    except Exception as exc:
        return {"ok": False, "error": f"GETTSIM konnte nicht gestartet werden: {exc}"}
    text = stdout.decode("utf-8", errors="replace").strip()
    lines = [line for line in text.splitlines() if line.strip()]
    if lines:
        try:
            return json.loads(lines[-1])
        except Exception:
            pass
    err = (stderr.decode("utf-8", errors="replace") or text)[-1200:].strip()
    return {"ok": False, "error": f"GETTSIM-Worker fehlgeschlagen (Exit {proc.returncode}): {err}"}
