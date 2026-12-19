"""E-Rechnung prüfen mit dem KoSIT-Validator (XRechnung/ZUGFeRD)."""
from __future__ import annotations

import asyncio
import glob
import io
import shutil
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from pypdf import PdfReader

from . import config


class EinvoiceError(RuntimeError):
    pass


def kosit_status() -> dict:
    base = config.KOSIT_DIR
    jar: Path | None = None
    config_dir: Path | None = None
    scenarios: Path | None = None
    if base.exists():
        jars = sorted(glob.glob(str(base / "validator*-standalone.jar"))) or sorted(
            glob.glob(str(base / "*.jar"))
        )
        if jars:
            jar = Path(jars[-1])
        for candidate in (base / "xrechnung", base):
            if (candidate / "scenarios.xml").exists():
                config_dir = candidate
                scenarios = candidate / "scenarios.xml"
                break
    java = shutil.which("java")
    ready = bool(jar and config_dir and scenarios and java)
    return {
        "ready": ready,
        "java": bool(java),
        "jar": str(jar) if jar else "",
        "config_dir": str(config_dir) if config_dir else "",
        "scenarios": str(scenarios) if scenarios else "",
        "error": "" if ready else (
            "KoSIT-Validator nicht installiert (java, validator.jar oder XRechnung-Konfiguration fehlt)."
        ),
    }


def _pdf_xml(data: bytes) -> bytes:
    try:
        reader = PdfReader(io.BytesIO(data))
        attachments = reader.attachments
    except Exception as exc:
        raise EinvoiceError(f"PDF konnte nicht gelesen werden: {exc}") from exc
    for name, blobs in (attachments or {}).items():
        for blob in blobs:
            head = bytes(blob).lstrip()[:200].lower()
            if name.lower().endswith(".xml") or b"invoice" in head or b"crossindustryinvoice" in head:
                return bytes(blob)
    raise EinvoiceError(
        "PDF enthält keinen eingebetteten XML-Rechnungssatz (kein ZUGFeRD/Factur-X gefunden)."
    )


def _local(tag: str) -> str:
    return tag.split("}")[-1]


def parse_report(xml_bytes: bytes) -> dict:
    root = ET.fromstring(xml_bytes)
    valid = root.attrib.get("valid") == "true"
    engine = ""
    scenario = ""
    steps: list[dict] = []
    messages: list[dict] = []
    for el in root.iter():
        tag = _local(el.tag)
        if tag == "engine":
            for child in el:
                if _local(child.tag) == "name" and (child.text or "").strip():
                    engine = child.text.strip()
        elif tag == "scenarioMatched":
            for child in el:
                if _local(child.tag) == "scenario":
                    for name in child:
                        if _local(name.tag) == "name" and (name.text or "").strip():
                            scenario = name.text.strip()
                            break
        elif tag == "validationStepResult":
            steps.append({
                "id": el.attrib.get("id", ""),
                "valid": el.attrib.get("valid") == "true",
                "messages": 0,
            })
            for child in el:
                if _local(child.tag) == "message":
                    level = (child.attrib.get("level") or "information").lower()
                    text = (child.text or "").strip()
                    if not text:
                        continue
                    if steps:
                        steps[-1]["messages"] += 1
                    messages.append({
                        "level": level,
                        "code": child.attrib.get("code") or "",
                        "message_id": child.attrib.get("id") or "",
                        "xpath": child.attrib.get("xpathLocation") or "",
                        "text": text,
                    })
    errors = [m for m in messages if m["level"] in ("error", "fatal")]
    warnings = [m for m in messages if m["level"] in ("warning", "warn")]
    infos = [
        m for m in messages
        if m not in errors and m not in warnings and m["level"] in ("information", "info")
    ]
    return {
        "valid": valid,
        "engine": engine,
        "scenario": scenario,
        "steps": steps,
        "errors": errors,
        "warnings": warnings,
        "infos": infos,
    }


async def validate_invoice(data: bytes, filename: str) -> dict:
    status = kosit_status()
    if not status["ready"]:
        raise EinvoiceError(status["error"])
    if not data:
        raise EinvoiceError("Leere Datei.")
    if len(data) > 15 * 1024 * 1024:
        raise EinvoiceError("Datei zu groß (maximal 15 MB).")
    source_name = filename or "invoice.xml"
    if source_name.lower().endswith(".pdf") or data[:5].lstrip() == b"%PDF-":
        data = _pdf_xml(data)
    if not data.lstrip()[:1] == b"<":
        raise EinvoiceError("Datei ist kein XML und kein PDF mit eingebettetem XML-Rechnungssatz.")

    job_id = uuid.uuid4().hex
    tmp = config.TMP_DIR / f"einvoice-{job_id}"
    outdir = tmp / "out"
    try:
        outdir.mkdir(parents=True, exist_ok=True)
        input_path = tmp / "invoice.xml"
        input_path.write_bytes(data)
        cmd = [
            "java", "-jar", status["jar"],
            "-s", status["scenarios"],
            "-r", status["config_dir"],
            "-h", "-o", str(outdir), str(input_path),
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=100)
        except asyncio.TimeoutError as exc:
            proc.kill()
            raise EinvoiceError("KoSIT-Validator hat das Zeitlimit (100 s) überschritten.") from exc
        report_xml = outdir / "invoice-report.xml"
        report_html = outdir / "invoice-report.html"
        if not report_xml.exists():
            tail = (stdout + b"\n" + stderr).decode("utf-8", errors="replace")[-1200:]
            raise EinvoiceError(
                "Der Validator hat keinen Prüfbericht erzeugt (kein passendes XRechnung-Szenario "
                f"oder kein gültiges XML). Ausgabe: {tail.strip()}"
            )
        parsed = parse_report(report_xml.read_bytes())
        config.EINVOICE_DIR.mkdir(parents=True, exist_ok=True)
        html_target = config.EINVOICE_DIR / f"{job_id}.html"
        if report_html.exists():
            html_target.write_bytes(report_html.read_bytes())
        else:
            html_target.write_text(
                "<!doctype html><meta charset='utf-8'><body><pre>Kein HTML-Bericht erzeugt.</pre></body>",
                encoding="utf-8",
            )
        parsed.update({
            "report_id": job_id,
            "html_url": f"/api/einvoice/reports/{job_id}",
            "filename": source_name,
            "stdout": stdout.decode("utf-8", errors="replace")[-1500:],
        })
        return parsed
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def report_path(report_id: str) -> Path | None:
    if not report_id.isalnum():
        return None
    path = config.EINVOICE_DIR / f"{report_id}.html"
    return path if path.exists() else None
