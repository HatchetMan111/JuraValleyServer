"""Rechtsdaten: Open Legal Data API (Urteile, Gesetze, Zitate) + amtliche Gesetze (GII)."""
from __future__ import annotations

import re
import io
import time
import zipfile
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import urlencode

import httpx
from bs4 import BeautifulSoup

from . import config, db, settings

OLD_API = "https://de.openlegaldata.io/api"
OLD_WEB = "https://de.openlegaldata.io"
GII_TOC_URL = "https://www.gesetze-im-internet.de/gii-toc.xml"
_SLUG_RE = re.compile(r"gesetze-im-internet\.de/([^/]+)/xml\.zip")


class LegalError(RuntimeError):
    pass


def html_to_text(value: str | None) -> str:
    if not value:
        return ""
    soup = BeautifulSoup(value, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for tag in soup.find_all(
        ["p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "dt", "dd"]
    ):
        tag.append("\n")
    text = soup.get_text()
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def clean_snippet(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", BeautifulSoup(value, "html.parser").get_text(" ")).strip()


def _cache_key(path: str, params: dict) -> str:
    clean = {k: str(v) for k, v in params.items() if v not in (None, "")}
    return "old:" + path + "?" + urlencode(sorted(clean.items()))


def _headers() -> dict:
    headers = {"User-Agent": config.USER_AGENT, "Accept": "application/json"}
    token = settings.get_secret("oldp_api_token")
    if token:
        headers["Authorization"] = f"Token {token}"
    return headers


async def _old_get(path: str, params: dict | None = None, ttl: int = 3600) -> Any:
    params = params or {}
    key = _cache_key(path, params)
    cached = db.cache_get(key)
    if cached is not None:
        return cached
    try:
        async with httpx.AsyncClient(timeout=25, headers=_headers()) as client:
            resp = await client.get(OLD_API + path, params={
                k: v for k, v in params.items() if v not in (None, "")
            })
    except httpx.HTTPError as exc:
        raise LegalError(f"Open Legal Data nicht erreichbar: {exc}") from exc
    if resp.status_code == 429:
        raise LegalError(
            "Open Legal Data Rate-Limit erreicht (anonym 100/Tag). "
            "In den Einstellungen ein kostenloses API-Token hinterlegen (1.000/Stunde)."
        )
    if resp.status_code >= 400:
        raise LegalError(f"Open Legal Data API-Fehler {resp.status_code}: {resp.text[:200]}")
    try:
        data = resp.json()
    except Exception as exc:
        raise LegalError("Open Legal Data lieferte keine gültige JSON-Antwort.") from exc
    db.cache_set(key, data, ttl=ttl)
    return data


async def search_cases(
    query: str,
    *,
    court_jurisdiction: str = "",
    decision_type: str = "",
    cited_law_book: str = "",
    cited_law_section: str = "",
    start_date: str = "",
    end_date: str = "",
    page_size: int = 10,
) -> dict:
    params = {
        "text": query.strip(),
        "page_size": max(1, min(int(page_size), 25)),
        "court_jurisdiction": court_jurisdiction.strip(),
        "decision_type": decision_type.strip(),
        "cited_law_book": cited_law_book.strip().lower(),
        "cited_law_section": cited_law_section.strip(),
        "start_date": start_date.strip(),
        "end_date": end_date.strip(),
    }
    data = await _old_get("/cases/search/", params, ttl=1800)
    results = []
    for item in data.get("results", []):
        results.append({
            "id": item.get("id"),
            "slug": item.get("slug"),
            "court": item.get("court"),
            "court_jurisdiction": item.get("court_jurisdiction"),
            "court_level_of_appeal": item.get("court_level_of_appeal"),
            "decision_type": item.get("decision_type") or item.get("type"),
            "date": item.get("date"),
            "citing_cases_count": item.get("citing_cases_count", 0),
            "snippets": [
                clean_snippet(s.get("text", "")) for s in (item.get("snippets") or [])
            ],
        })
    return {"count": data.get("count", 0), "results": results, "source": "openlegaldata"}


async def get_case(case_id: int) -> dict:
    data = await _old_get(f"/cases/{int(case_id)}/", ttl=86400)
    content = html_to_text(data.get("content") or "")
    return {
        "id": data.get("id"),
        "slug": data.get("slug"),
        "court": (data.get("court") or {}).get("name") or data.get("court"),
        "court_slug": (data.get("court") or {}).get("slug"),
        "file_number": data.get("file_number"),
        "date": data.get("date"),
        "type": data.get("type"),
        "ecli": data.get("ecli"),
        "content_text": content,
        "content_length": len(content),
        "api_url": f"{OLD_API}/cases/{data.get('id')}/",
    }


async def search_laws(query: str, book_code: str = "", page_size: int = 10) -> dict:
    params = {
        "text": query.strip(),
        "book_code": book_code.strip(),
        "page_size": max(1, min(int(page_size), 25)),
    }
    data = await _old_get("/laws/search/", params, ttl=1800)
    results = []
    for item in data.get("results", []):
        results.append({
            "id": item.get("id"),
            "book_code": item.get("book_code"),
            "title": item.get("title"),
            "snippets": [
                clean_snippet(s.get("text", "")) for s in (item.get("snippets") or [])
            ],
        })
    return {"count": data.get("count", 0), "results": results, "source": "openlegaldata"}


async def get_law(law_id: int) -> dict:
    data = await _old_get(f"/laws/{int(law_id)}/", ttl=86400)
    content = html_to_text(data.get("content") or "")
    return {
        "id": data.get("id"),
        "book_code": data.get("book_code"),
        "book_slug": data.get("book_slug"),
        "section": data.get("section"),
        "title": data.get("title"),
        "content_text": content,
        "content_length": len(content),
        "api_url": f"{OLD_API}/laws/{data.get('id')}/",
    }


async def validate_citation(citation: str, citation_type: str = "") -> dict:
    params = {"citation": citation.strip()}
    if citation_type:
        params["type"] = citation_type
    return await _old_get("/citations/validate/", params, ttl=3600)


# ── Amtliche Gesetze (gesetze-im-internet.de) ────────────────────────────────

def toc_count() -> int:
    row = db.one("SELECT COUNT(*) AS n FROM law_toc")
    return int(row["n"]) if row else 0


def refresh_toc() -> int:
    try:
        resp = httpx.get(
            GII_TOC_URL,
            timeout=40,
            headers={"User-Agent": config.USER_AGENT},
            follow_redirects=True,
        )
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise LegalError(f"gii-toc.xml nicht erreichbar: {exc}") from exc
    try:
        root = ET.fromstring(resp.content)
    except ET.ParseError as exc:
        raise LegalError(f"gii-toc.xml nicht lesbar: {exc}") from exc

    now = db.now_iso()
    rows: list[tuple[str, str, str, str]] = []
    seen: set[str] = set()
    for item in root.iter():
        if item.tag.split("}")[-1] != "item":
            continue
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        match = _SLUG_RE.search(link)
        if not title or not match:
            continue
        slug = match.group(1)
        if slug in seen:
            continue
        seen.add(slug)
        url = re.sub(r"^http://", "https://", link)
        rows.append((slug, title, url, now))
    if not rows:
        raise LegalError("gii-toc.xml enthielt keine Gesetze.")
    with db.connect() as con:
        con.execute("DELETE FROM law_toc")
        con.executemany(
            "INSERT INTO law_toc(slug, title, xml_url, updated_at) VALUES (?, ?, ?, ?)",
            rows,
        )
        con.commit()
    return len(rows)


def ensure_toc() -> int:
    count = toc_count()
    if count == 0:
        try:
            count = refresh_toc()
        except LegalError:
            return 0
    return count


def search_toc(query: str = "", limit: int = 60) -> dict:
    limit = max(1, min(int(limit), 200))
    q = query.strip()
    if q:
        like = f"%{q}%"
        prefix = f"{q}%"
        rows = db.query(
            "SELECT slug, title, xml_url FROM law_toc "
            "WHERE title LIKE ? OR slug LIKE ? "
            "ORDER BY CASE WHEN slug = ? COLLATE NOCASE THEN 0 "
            "WHEN LOWER(title) LIKE LOWER(?) THEN 1 ELSE 2 END, "
            "title COLLATE NOCASE LIMIT ?",
            (like, like, q, prefix, limit),
        )
    else:
        rows = db.query(
            "SELECT slug, title, xml_url FROM law_toc ORDER BY title COLLATE NOCASE LIMIT ?",
            (limit,),
        )
    total = toc_count()
    return {"count": total, "results": rows, "source": "gesetze-im-internet"}


def _local(tag: str) -> str:
    return tag.split("}")[-1]


def _norm_text(norm: ET.Element) -> str:
    parts: list[str] = []
    for text_node in norm.iter():
        if _local(text_node.tag) == "Content":
            parts.append(html_to_text(ET.tostring(text_node, encoding="unicode")))
    return "\n\n".join(p for p in parts if p).strip()


def parse_gii_xml(xml_text: str, fallback_title: str, slug: str) -> dict:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise LegalError(f"Gesetzes-XML nicht lesbar: {exc}") from exc
    title = fallback_title
    short = ""
    stand = ""
    sections: list[dict] = []
    for norm in root.iter():
        if _local(norm.tag) != "norm":
            continue
        meta = next(
            (child for child in norm if _local(child.tag) == "metadaten"), None
        )
        fields: dict[str, str] = {}
        if meta is not None:
            for child in meta.iter():
                key = _local(child.tag)
                text = (child.text or "").strip()
                if key == "standkommentar" and text and not stand:
                    stand = text
                if key in ("jurabk", "enbez", "titel", "langue") and text:
                    fields.setdefault(key, text)
        if fields.get("jurabk") and not short:
            short = fields["jurabk"]
        if fields.get("langue") and title == fallback_title:
            title = fields["langue"]
        body = _norm_text(norm)
        if not body:
            continue
        label = fields.get("enbez") or fields.get("jurabk") or ""
        sec_title = fields.get("titel") or ""
        sections.append({"label": label, "title": sec_title, "text": body})
    return {
        "slug": slug,
        "title": title,
        "short": short,
        "stand": stand,
        "sections": sections,
        "section_count": len(sections),
        "source_url": f"https://www.gesetze-im-internet.de/{slug}/",
    }


def _unwrap_gii_payload(raw: bytes) -> bytes:
    """gesetze-im-internet liefert je Gesetz ein ZIP (xml.zip) oder direkt XML."""
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".xml")]
            if not names:
                raise LegalError("Gesetzes-ZIP enthält keine XML-Datei.")
            return zf.read(names[0])
    return raw


def fetch_toc_law_sync(slug: str, force: bool = False) -> dict:
    row = db.one("SELECT * FROM law_toc WHERE slug = ?", (slug,))
    if not row:
        raise LegalError(f"Gesetz '{slug}' nicht im amtlichen Inhaltsverzeichnis gefunden.")
    path = config.LAW_CACHE_DIR / f"{slug}.xml"
    fresh = path.exists() and (time.time() - path.stat().st_mtime < 7 * 86400)
    if force or not fresh:
        try:
            resp = httpx.get(
                row["xml_url"],
                timeout=40,
                headers={"User-Agent": config.USER_AGENT},
                follow_redirects=True,
            )
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            if path.exists():
                pass  # alter Cache als Fallback
            else:
                raise LegalError(f"Gesetz '{slug}' konnte nicht geladen werden: {exc}") from exc
        else:
            config.LAW_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            path.write_bytes(_unwrap_gii_payload(resp.content))
    data = path.read_bytes()
    xml_text = _unwrap_gii_payload(data).decode("utf-8", errors="ignore")
    return parse_gii_xml(xml_text, row["title"], slug)


async def fetch_toc_law(slug: str, force: bool = False) -> dict:
    import asyncio

    return await asyncio.to_thread(fetch_toc_law_sync, slug, force)


async def search_in_toc_law(slug: str, query: str, limit: int = 5) -> dict:
    import asyncio

    law = await fetch_toc_law(slug)
    needle = query.strip().lower()
    hits = []
    for sec in law["sections"]:
        hay = (sec["label"] + " " + sec["title"]).lower()
        text = sec["text"]
        idx = text.lower().find(needle)
        if needle and idx < 0 and needle not in hay:
            continue
        excerpt = text[:300]
        if idx >= 0:
            start = max(0, idx - 120)
            excerpt = text[start:start + 420]
        hits.append({
            "label": sec["label"],
            "title": sec["title"],
            "excerpt": excerpt.strip(),
        })
        if len(hits) >= limit:
            break
    return {"slug": slug, "title": law["title"], "query": query, "hits": hits}
