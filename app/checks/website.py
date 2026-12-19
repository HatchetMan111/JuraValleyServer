"""Website-Vorprüfung: Impressum, Datenschutz, Tracker, Cookies, HTTPS (statisch)."""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from .. import config, db
from . import dedupe, finding, save_report, score_findings
from . import llm as llm_mod


class CheckError(RuntimeError):
    pass


ROLE_PATTERNS = [
    ("impressum", re.compile(r"impressum|imprint", re.I)),
    ("datenschutz", re.compile(r"datenschutz|datenschutzerkl|privacy", re.I)),
    ("agb", re.compile(r"(?:^|[/#\-_])agb(?:$|[/#\-_.])|allgemeine gesch(?:ä|ae)ftsbedingungen|\bterms\b", re.I)),
    ("widerruf", re.compile(r"widerruf", re.I)),
    ("kontakt", re.compile(r"kontakt|contact", re.I)),
]

TRACKERS = [
    ("google-analytics.com", "Google Analytics", "high"),
    ("googletagmanager.com", "Google Tag Manager", "high"),
    ("googleadservices.com", "Google Ads", "high"),
    ("doubleclick.net", "Google DoubleClick", "high"),
    ("connect.facebook.net", "Meta Pixel/SDK", "high"),
    ("facebook.com/tr", "Meta Pixel", "high"),
    ("hotjar.com", "Hotjar", "medium"),
    ("clarity.ms", "Microsoft Clarity", "medium"),
    ("tiktok.com", "TikTok", "high"),
    ("linkedin.com", "LinkedIn Insight/Embed", "medium"),
    ("xing.com", "Xing", "medium"),
    ("fonts.googleapis.com", "Google Fonts (extern)", "medium"),
    ("fonts.gstatic.com", "Google Fonts (extern)", "medium"),
    ("youtube.com/embed", "YouTube-Embed", "medium"),
    ("player.vimeo.com", "Vimeo-Embed", "low"),
    ("cdn.jsdelivr.net", "externes CDN (jsDelivr)", "low"),
    ("cdnjs.cloudflare.com", "externes CDN (cdnjs)", "low"),
    ("unpkg.com", "externes CDN (unpkg)", "low"),
    ("matomo", "Matomo (ggf. selbst gehostet)", "info"),
    ("plausible.io", "Plausible Analytics", "info"),
]

TRACKING_COOKIES = re.compile(
    r"^(_ga|_gid|_gat|_fbp|_fbc|_hjid|_hjSession|IDE|NID|fr|_tt_enable_cookie|_ttp|__hs)", re.I
)

SKIP_EXT = re.compile(
    r"\.(pdf|zip|rar|7z|gz|tar|jpg|jpeg|png|gif|webp|svg|ico|css|js|mjs|mp4|mp3|woff2?|ttf|eot|docx?|xlsx?|pptx?)$",
    re.I,
)


def _normalize_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        raise CheckError("Keine URL angegeben.")
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url) and not re.match(r"^https?://", url, re.I):
        raise CheckError("Ungültige URL (nur http/https erlaubt).")
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise CheckError("Ungültige URL.")
    return url


def _norm_key(url: str) -> str:
    p = urlparse(url)
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return f"{host}{p.path.rstrip('/') or '/'}?{p.query}"


def _same_host(url: str, base_host: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host == base_host


def _role_for(href: str, label: str) -> str:
    hay = f"{href} {label}"
    for role, pattern in ROLE_PATTERNS:
        if pattern.search(hay):
            return role
    return ""


def _parse_page(page_url: str, html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True)[:200] if soup.title else ""
    resources: list[tuple[str, str]] = []
    for tag, attr in (
        ("script", "src"), ("iframe", "src"), ("link", "href"), ("img", "src"),
        ("source", "src"), ("video", "src"), ("embed", "src"),
    ):
        for el in soup.find_all(tag):
            val = el.get(attr)
            if val and not str(val).startswith(("data:", "#", "javascript:")):
                resources.append((tag, urljoin(page_url, str(val))))
    anchors: list[tuple[str, str]] = []
    for a in soup.find_all("a", href=True):
        href = urljoin(page_url, str(a.get("href")))
        label = " ".join(a.get_text(" ", strip=True).split())[:120]
        anchors.append((href, label))
    forms = [urljoin(page_url, f.get("action") or page_url) for f in soup.find_all("form")]
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    text = " ".join(soup.get_text(" ", strip=True).split())
    consent = bool(
        re.search(r"cookie|consent|einwilligung|zustimm|akzeptier|alle cookies|datenschutzeinstellungen", html, re.I)
    )
    return {
        "title": title,
        "resources": resources,
        "anchors": anchors,
        "forms": forms,
        "text": text,
        "consent": consent,
    }


async def _fetch(client: httpx.AsyncClient, url: str) -> dict:
    try:
        resp = await client.get(url)
    except Exception as exc:
        return {"url": url, "final_url": url, "status": 0, "error": str(exc), "html": "", "cookies": [], "headers": {}}
    ctype = (resp.headers.get("content-type") or "").lower()
    html = ""
    if "html" in ctype or "xml" in ctype or not ctype:
        try:
            html = resp.text
        except Exception:
            html = ""
    cookies = []
    for key, value in resp.headers.multi_items():
        if key.lower() == "set-cookie" and "=" in value:
            cookies.append(value.split("=", 1)[0].strip())
    return {
        "url": url,
        "final_url": str(resp.url),
        "status": resp.status_code,
        "error": "",
        "html": html[:3_000_000],
        "cookies": cookies,
        "headers": dict(resp.headers),
    }


def _check_impressum(text: str) -> dict:
    return {
        "email": bool(re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)),
        "phone": bool(re.search(r"(?:\+49|0049|0)\s?[\d][\d\s/()\-]{6,}", text)),
        "street": bool(re.search(
            r"\b[A-ZÄÖÜ][A-Za-zÄÖÜäöüß.\-]*(?:stra(?:ß|ss)e|str\.?|weg|platz|allee|ring|gasse|damm|ufer)\s+\d+[a-zA-Z]?",
            text,
        )),
        "zip_city": bool(re.search(r"\b\d{5}\s+[A-ZÄÖÜ][a-zäöüß.\-]+", text)),
        "register": bool(re.search(r"(HR[AB]\s*\d+|Handelsregister|Vereinsregister|Registergericht)", text, re.I)),
        "vat": bool(re.search(r"DE\s?\d{9}|USt-?Id(?:Nr\.?|Nummer)?", text, re.I)),
        "responsible": bool(re.search(
            r"§\s*18\s*(?:Abs\.\s*\d+\s*)?MStV|V\.?\s*i\.?\s*S\.?\s*d\.?\s*P|Verantwortlich(?:er|e)?\s+(?:i\.\s*S\.\s*d\.|für den Inhalt)",
            text, re.I,
        )),
        "legal_form": bool(re.search(r"\b(GmbH|UG|AG|e\.\s*K\.|e\.\s*V\.|KG|OHG|GbR|SE|Einzelunternehmen|Inhaber(?:in)?)\b", text)),
        "odr": bool(re.search(r"ec\.europa\.eu/consumers/odr|OS-Plattform|Streitbeilegung", text, re.I)),
    }


DATENSCHUTZ_KEYWORDS = {
    "verantwortlich": r"verantwortlich",
    "zweck": r"zweck",
    "rechtsgrundlage": r"rechtsgrundlage|art\.?\s*6",
    "empfaenger": r"empfänger|empfaenger|dritter|auftragsverarbeit",
    "drittland": r"drittland|eu|ewr|usa|standardvertrag",
    "rechte": r"auskunft|berichtigung|löschung|widerspruch|betroffenenrechte",
    "beschwerde": r"beschwerderecht|aufsichtsbehörde",
    "hosting": r"hosting|server-log|serverlog",
    "cookies": r"cookie|einwilligung|tdddg|ttdsg",
}


def _datenschutz_score(text: str) -> dict:
    hits = {key: bool(re.search(pattern, text, re.I)) for key, pattern in DATENSCHUTZ_KEYWORDS.items()}
    return {"hits": hits, "count": sum(1 for v in hits.values() if v), "total": len(hits)}


async def run_website_check(
    url: str,
    *,
    max_pages: int = 6,
    use_llm: bool = True,
    llm_provider: str = "",
    llm_model: str = "",
    save: bool = True,
) -> dict:
    target = _normalize_url(url)
    max_pages = max(1, min(int(max_pages), 12))
    headers = {"User-Agent": config.USER_AGENT, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8"}
    pages: list[dict] = []
    all_cookies: list[str] = []
    async with httpx.AsyncClient(follow_redirects=True, timeout=15, headers=headers) as client:
        home = await _fetch(client, target)
        if home["error"] or home["status"] == 0:
            raise CheckError(f"Website nicht erreichbar: {home['error']}")
        if home["status"] >= 400:
            raise CheckError(f"Website antwortet mit HTTP {home['status']}.")
        home_parsed = _parse_page(home["final_url"], home["html"])
        home.update(parsed=home_parsed, role="home")
        pages.append(home)
        all_cookies.extend(home["cookies"])
        visited = {_norm_key(home["final_url"])}
        final_url = home["final_url"]
        base_host = (urlparse(final_url).hostname or "").lower()
        if base_host.startswith("www."):
            base_host = base_host[4:]

        role_queue: list[tuple[str, str]] = []
        other_queue: list[str] = []
        seen_roles: set[str] = set()
        for href, label in home_parsed["anchors"]:
            if not href.lower().startswith(("http://", "https://")):
                continue
            if not _same_host(href, base_host):
                continue
            key = _norm_key(href)
            if key in visited or SKIP_EXT.search(urlparse(href).path):
                continue
            role = _role_for(href, label)
            if role and role not in seen_roles and role != "kontakt":
                seen_roles.add(role)
                role_queue.append((href, role))
            elif len(other_queue) < 24:
                other_queue.append(href)
        queue: list[tuple[str, str]] = list(role_queue)
        for href in other_queue:
            if len(queue) >= max_pages:
                break
            queue.append((href, ""))

        while queue and len(pages) < max_pages:
            href, role = queue.pop(0)
            key = _norm_key(href)
            if key in visited:
                continue
            visited.add(key)
            page = await _fetch(client, href)
            if page["error"] or page["status"] >= 400 or not page["html"]:
                page["parsed"] = None
            else:
                page["parsed"] = _parse_page(page["final_url"], page["html"])
                all_cookies.extend(page["cookies"])
            page["role"] = role
            pages.append(page)

        # Fehlende Pflichtseiten über übliche Pfade suchen
        present_roles = {p["role"] for p in pages}
        probes = {
            "impressum": ["/impressum", "/impressum.html", "/imprint"],
            "datenschutz": ["/datenschutz", "/datenschutzerklaerung", "/datenschutz.html", "/privacy"],
        }
        for role, paths in probes.items():
            if role in present_roles:
                continue
            for path in paths:
                probe_url = urljoin(final_url, path)
                if _norm_key(probe_url) in visited:
                    continue
                visited.add(_norm_key(probe_url))
                page = await _fetch(client, probe_url)
                if page["error"] or page["status"] != 200 or not page["html"]:
                    continue
                parsed = _parse_page(page["final_url"], page["html"])
                low = (parsed["title"] + " " + parsed["text"][:1500]).lower()
                valid = False
                if role == "impressum" and ("impressum" in low or "imprint" in low or "@" in parsed["text"]):
                    valid = True
                if role == "datenschutz" and ("datenschutz" in low or "datenschutzer" in low or "privacy" in low):
                    valid = True
                if valid:
                    page["parsed"] = parsed
                    page["role"] = role
                    all_cookies.extend(page["cookies"])
                    pages.append(page)
                    break

    findings: list[dict] = []
    by_role = {p["role"]: p for p in pages if p.get("parsed")}
    home_text = home_parsed["text"]
    home_low = home_text.lower()

    if not final_url.lower().startswith("https://"):
        findings.append(finding(
            "web-no-https", "high", "technik",
            "Website wird nicht über HTTPS ausgeliefert",
            "Die Startseite ist nur unverschlüsselt erreichbar. Das gefährdet Nutzerdaten und "
            "spricht gegen Sorgfaltspflichten (Art. 32 DSGVO, § 19 DDG).",
            evidence=[final_url],
            recommendation="TLS-Zertifikat einrichten und HTTP auf HTTPS umleiten.",
            law="Art. 32 DSGVO",
        ))

    # ── Impressum ─────────────────────────────────────────────────────────
    imp = by_role.get("impressum")
    imp_checks: dict = {}
    if not imp:
        findings.append(finding(
            "web-impressum-missing", "high", "impressum",
            "Kein Impressum gefunden",
            "Weder ein Impressum-Link noch eine Impressumsseite unter den üblichen Pfaden "
            "wurde erkannt. Geschäftsmäßige digitale Dienste brauchen eine Anbieterkennzeichnung.",
            evidence=[final_url],
            recommendation="Impressum mit Anbieter, Anschrift, E-Mail, ggf. Register/USt-IdNr. erstellen und in der Footer-Navigation verlinken.",
            law="§ 5 DDG",
        ))
    else:
        text = imp["parsed"]["text"]
        imp_checks = _check_impressum(text)
        if not imp_checks["email"]:
            findings.append(finding(
                "web-impressum-email", "high", "impressum",
                "Keine E-Mail-Adresse im Impressum erkannt",
                "Die Anbieterkennzeichnung muss eine schnelle elektronische Kontaktaufnahme ermöglichen.",
                evidence=[imp["url"]],
                recommendation="E-Mail-Adresse (und ggf. Telefon) im Impressum ergänzen.",
                law="§ 5 DDG",
            ))
        if not (imp_checks["street"] and imp_checks["zip_city"]):
            findings.append(finding(
                "web-impressum-address", "medium", "impressum",
                "Postanschrift im Impressum nicht vollständig erkannt",
                "Es wurde keine vollständige Postanschrift (Straße, Hausnummer, PLZ, Ort) gefunden (Heuristik).",
                evidence=[imp["url"]],
                recommendation="Vollständige ladungsfähige Anschrift im Impressum prüfen/ergänzen.",
                law="§ 5 DDG",
            ))
        if not imp_checks["legal_form"]:
            findings.append(finding(
                "web-impressum-name", "low", "impressum",
                "Anbieterbezeichnung nicht eindeutig erkannt (Heuristik)",
                "Es wurde keine übliche Rechtsform oder Inhaberangabe erkannt.",
                evidence=[imp["url"]],
                recommendation="Firmenname/Inhaber im Impressum klar benennen.",
                law="§ 5 DDG",
            ))
        if not (imp_checks["register"] or imp_checks["vat"]):
            findings.append(finding(
                "web-impressum-register", "info", "impressum",
                "Keine Registernummer oder USt-IdNr. erkannt",
                "Registernummer und USt-IdNr. sind nur geschuldet, wenn eine Registereintragung bzw. "
                "USt-IdNr. vorhanden ist (nicht immer zwingend).",
                evidence=[imp["url"]],
                law="§ 5 DDG",
            ))
        if not imp_checks["responsible"]:
            findings.append(finding(
                "web-impressum-mstv", "info", "impressum",
                "Keine Angabe zu § 18 MStV (V. i. S. d. P.) erkannt",
                "Für journalistisch-redaktionelle Angebote ist eine verantwortliche Person zu nennen; "
                "ob das hier einschlägig ist, muss individuell geprüft werden.",
                evidence=[imp["url"]],
                law="§ 18 MStV",
            ))

    # ── Datenschutz ────────────────────────────────────────────────────────
    ds = by_role.get("datenschutz")
    ds_checks: dict = {}
    if not ds:
        findings.append(finding(
            "web-datenschutz-missing", "high", "datenschutz",
            "Keine Datenschutzerklärung gefunden",
            "Es wurde weder ein Datenschutz-Link noch eine Datenschutzseite unter den üblichen Pfaden erkannt.",
            evidence=[final_url],
            recommendation="Datenschutzerklärung nach Art. 13 DSGVO erstellen und verlinken.",
            law="Art. 13 DSGVO",
        ))
    else:
        ds_checks = _datenschutz_score(ds["parsed"]["text"])
        if ds_checks["count"] < 4:
            findings.append(finding(
                "web-datenschutz-knapp", "medium", "datenschutz",
                "Datenschutzerklärung wirkt sehr knapp",
                f"Nur {ds_checks['count']} von {ds_checks['total']} typischen Pflichtangaben (Verantwortlicher, "
                "Zwecke, Rechtsgrundlage, Empfänger, Rechte, Cookies …) wurden erkannt (Heuristik).",
                evidence=[ds["url"]],
                recommendation="Datenschutzerklärung auf Vollständigkeit (Art. 13/14 DSGVO) prüfen lassen.",
                law="Art. 13 DSGVO",
            ))

    # ── Tracker / Cookies ──────────────────────────────────────────────────
    tracker_hits: dict[tuple[str, str], dict] = {}
    external_hosts: set[str] = set()
    mixed_content: list[str] = []
    for page in pages:
        parsed = page.get("parsed")
        if not parsed or not page.get("html"):
            continue
        for tag, res_url in parsed["resources"]:
            p = urlparse(res_url)
            host = (p.hostname or "").lower()
            if not host:
                continue
            if not _same_host(res_url, base_host):
                external_hosts.add(host)
            if final_url.lower().startswith("https://") and res_url.lower().startswith("http://"):
                mixed_content.append(f"{tag}: {res_url}")
            full = f"{host}{p.path}".lower()
            for domain, name, severity in TRACKERS:
                if domain in full or domain == host or host.endswith("." + domain):
                    key = (name, severity)
                    hit = tracker_hits.setdefault(key, {"name": name, "severity": severity, "hosts": set(), "pages": set(), "urls": set()})
                    hit["hosts"].add(host)
                    hit["pages"].add(page["url"])
                    hit["urls"].add(res_url[:180])
                    if page.get("role") == "home":
                        hit.setdefault("on_home", True)
                    break
        if parsed["consent"]:
            page["consent"] = True

    tracker_list = []
    for hit in sorted(tracker_hits.values(), key=lambda h: ({"high": 0, "medium": 1, "low": 2, "info": 3}.get(h["severity"], 4), h["name"])):
        item = {
            "name": hit["name"],
            "severity": hit["severity"],
            "hosts": sorted(hit["hosts"]),
            "pages": sorted(hit["pages"]),
            "urls": sorted(hit["urls"])[:4],
            "on_home": bool(hit.get("on_home")),
        }
        tracker_list.append(item)
        if hit["severity"] == "info":
            continue
        if hit["severity"] == "high":
            findings.append(finding(
                f"web-tracker-{hit['name'].lower().replace(' ', '-').replace('/', '-')}",
                "high", "tracker",
                f"Tracker/Ad-Dienst eingebunden: {hit['name']}",
                "Der Dienst ist bereits im HTML referenziert. Werbe-/Analyse-Tracker dürfen ohne vorherige "
                "Einwilligung grundsätzlich nicht geladen werden; ob er tatsächlich vor Einwilligung lädt, "
                "sollte im Browser-Netzwerkmitschnitt geprüft werden.",
                evidence=item["urls"] + item["pages"],
                recommendation="Einwilligung vor Laden über ein CMP sicherstellen (Art. 6, § 25 TDDDG) oder Dienst entfernen.",
                law="§ 25 TDDDG, Art. 6 DSGVO",
            ))
        elif hit["severity"] == "medium":
            findings.append(finding(
                f"web-thirdparty-{hit['name'].lower().replace(' ', '-').replace('/', '-')}",
                "medium", "tracker",
                f"Externer Dienst eingebunden: {hit['name']}",
                "Es besteht eine Einbindung eines externen Dienstes. Je nach Kontext (Schriften, Videos, Karten, "
                "Analyse) sind Einwilligung/Datenschutzhinweis und ggf. ein lokales Hosting zu prüfen.",
                evidence=item["urls"] + item["pages"],
                recommendation="Einwilligung/LI-Bewertung prüfen; Fonts und Skripte möglichst lokal hosten.",
                law="Art. 6 DSGVO, § 25 TDDDG",
            ))
        else:
            findings.append(finding(
                f"web-thirdparty-{hit['name'].lower().replace(' ', '-').replace('/', '-')}",
                "low", "tracker",
                f"Externe Ressource eingebunden: {hit['name']}",
                "Externe CDN-/Ressourcen-Einbindung (u. U. Übermittlung der IP-Adresse, Ausfallrisiko).",
                evidence=item["urls"] + item["pages"],
                recommendation="Ressourcen lokal hosten oder Datenschutzerklärung/AV-Verträge prüfen.",
            ))

    if mixed_content:
        findings.append(finding(
            "web-mixed-content", "medium", "technik",
            "Unverschlüsselte Ressourcen auf HTTPS-Seite (Mixed Content)",
            "Auf einer HTTPS-Seite werden Ressourcen per http:// geladen.",
            evidence=mixed_content[:6],
            recommendation="Alle Ressourcen über HTTPS laden.",
            law="Art. 32 DSGVO",
        ))

    unique_cookies = sorted(set(all_cookies))
    tracking_cookies = [c for c in unique_cookies if TRACKING_COOKIES.search(c)]
    if tracking_cookies:
        findings.append(finding(
            "web-tracking-cookies", "high", "cookies",
            "Tracking-Cookies werden bereits beim ersten Abruf gesetzt",
            "Der Server setzt Tracking-Cookies ohne ersichtliche Einwilligung (Server-Header Set-Cookie).",
            evidence=tracking_cookies[:8] + [final_url],
            recommendation="Tracking-Cookies erst nach dokumentierter Einwilligung setzen.",
            law="§ 25 TDDDG, Art. 6 DSGVO",
        ))
    has_consent_hint = any(p.get("parsed") and p["parsed"]["consent"] for p in pages)
    if unique_cookies and not has_consent_hint and not tracking_cookies:
        findings.append(finding(
            "web-cookies-no-consent", "medium", "cookies",
            "Cookies ohne erkennbaren Einwilligungshinweis",
            "Der Server setzt Cookies, im HTML wurde kein Cookie-/Consent-Hinweis erkannt (Heuristik).",
            evidence=unique_cookies[:8],
            recommendation="Cookie-Nutzung prüfen: technisch notwendige Cookies brauchen keine Einwilligung, alle anderen schon.",
            law="§ 25 TDDDG",
        ))
    if any(t["severity"] == "high" for t in tracker_list) and not has_consent_hint:
        findings.append(finding(
            "web-consent-missing", "medium", "cookies",
            "Kein Consent-Hinweis trotz eingebundener Tracker erkannt",
            "Es wurden Tracker im HTML gefunden, aber kein Hinweis auf Einwilligungsverwaltung.",
            evidence=[final_url],
            recommendation="Consent-Banner/Management einrichten und vor Trackern laden.",
            law="§ 25 TDDDG, Art. 6 DSGVO",
        ))
    if any(t["severity"] in ("high", "medium") for t in tracker_list) and ds and ds_checks.get("hits"):
        if not ds_checks["hits"].get("cookies") and not ds_checks["hits"].get("empfaenger"):
            findings.append(finding(
                "web-datenschutz-tracker-gap", "medium", "datenschutz",
                "Datenschutzerklärung erwähnt erkannte Tracker/Weitergaben nicht",
                "Die Datenschutzerklärung enthält keine erkennbaren Angaben zu Cookies/Einwilligung oder Empfängern, "
                "obwohl externe Dienste eingebunden sind.",
                evidence=[ds["url"]],
                recommendation="Angaben zu Cookies, Einwilligung und Empfängern ergänzen.",
                law="Art. 13 DSGVO",
            ))

    # ── Shop / AGB / Widerruf ──────────────────────────────────────────────
    shop_hint = bool(re.search(r"warenkorb|zur kasse|checkout|jetzt kaufen|in den warenkorb", home_low))
    shop_info = {"shop_hint": shop_hint}
    if shop_hint:
        if "agb" not in by_role:
            findings.append(finding(
                "web-agb-missing", "medium", "vertrag",
                "Kein AGB-Link erkannt (Shop-Indiz)",
                "Die Startseite wirkt wie ein Shop, ein Link auf AGB/allgemeine Geschäftsbedingungen wurde aber nicht gefunden.",
                evidence=[final_url],
                recommendation="AGB und Widerrufsbelehrung für Verbraucher verlinken und im Bestellprozess einbeziehen.",
                law="§ 312g, § 355 BGB, Art. 246a EGBGB",
            ))
        if "widerruf" not in by_role:
            findings.append(finding(
                "web-widerruf-missing", "medium", "vertrag",
                "Kein Widerrufs-Link erkannt (Shop-Indiz)",
                "Bei Verbraucherverträgen im Fernabsatz ist eine Widerrufsbelehrung vorgeschrieben.",
                evidence=[final_url],
                recommendation="Widerrufsbelehrung und Widerrufsformular bereitstellen.",
                law="Art. 246a EGBGB",
            ))

    findings = dedupe(findings)
    evidence = {
        "url": final_url,
        "pages": [{"url": p["final_url"], "role": p.get("role"), "status": p.get("status")} for p in pages],
        "impressum_checks": imp_checks,
        "datenschutz_checks": ds_checks,
        "trackers": tracker_list,
        "cookies": unique_cookies,
        "shop_hint": shop_hint,
        "findings": [{"id": f["id"], "severity": f["severity"], "title": f["title"]} for f in findings],
    }
    llm_result = {"used": False, "summary": "", "recommendations": [], "error": "LLM-Prüfung deaktiviert."}
    if use_llm:
        llm_result = await llm_mod.assess("website", final_url, evidence, llm_provider, llm_model)

    high = sum(1 for f in findings if f["severity"] == "high")
    medium = sum(1 for f in findings if f["severity"] == "medium")
    low = sum(1 for f in findings if f["severity"] == "low")
    score, risk = score_findings(findings)
    summary = (
        f"Statische Website-Vorprüfung von {final_url} ({len(pages)} Seite(n)): "
        f"{high} hohe, {medium} mittlere, {low} niedrige Auffälligkeit(en)."
    )
    data = {
        "kind": "website",
        "target": target,
        "url": final_url,
        "checked_at": db.now_iso(),
        "score": score,
        "risk_level": risk,
        "method": "Statische HTTP/HTML-Analyse (kein JavaScript-Rendering; Heuristiken)",
        "pages": evidence["pages"],
        "impressum": {"url": imp["url"] if imp else "", "checks": imp_checks},
        "datenschutz": {"url": ds["url"] if ds else "", **ds_checks},
        "trackers": tracker_list,
        "cookies": unique_cookies,
        "shop_hint": shop_hint,
        "findings": findings,
        "llm": llm_result,
        "summary": summary,
        "disclaimer": (
            "Automatisierte Vorprüfung – keine Rechtsberatung. Heuristiken können Fehlalarme "
            "und Sonderfälle (z. B. Vereine, rein private Angebote, besondere Rechtsformen) nicht abschließend beurteilen."
        ),
    }
    if save:
        data["id"] = save_report("website", target, data)
    return data
