#!/usr/bin/env python3
"""JuraValley – UI-QA (Playwright, Desktop + Mobil).

Prüft Dashboard, Rechtsdaten (Zitat-Prüfung, Gesetze A–Z), Steuerrechner,
Website-Check, Prüfberichte, Chat, Module und Einstellungen gegen eine laufende
Instanz. Legt Screenshots in /tmp/jv-shots ab.

    python3 harness/ui_qa.py http://10.120.1.xx:8795
"""
import os
import sys

os.makedirs("/tmp/jv-shots", exist_ok=True)
from playwright.sync_api import sync_playwright  # noqa: E402

base = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8795"
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, ("| " + str(detail) if detail and not cond else ""))


def shot(page, name):
    page.screenshot(path=f"/tmp/jv-shots/{name}.png", full_page=False)


with sync_playwright() as p:
    browser = p.chromium.launch()
    ctx = browser.new_context(viewport={"width": 1440, "height": 950})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
    page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)

    # ── Dashboard ───────────────────────────────────────────────────────────
    page.goto(base + "/", wait_until="domcontentloaded")
    page.wait_for_selector("text=Willkommen bei JuraValley", timeout=15000)
    page.wait_for_selector(".stat-grid", timeout=30000)
    page.wait_for_timeout(1500)
    check("dashboard hero visible", page.locator("h1:has-text('Willkommen bei JuraValley')").is_visible())
    check("dashboard stats visible", page.locator(".stat-card").count() >= 4)
    check("dashboard no overflow 1440", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"))
    shot(page, "01-dashboard")

    # ── Gesetze & Urteile: Zitat prüfen ────────────────────────────────────
    page.click("button.nav-item:has-text('Gesetze & Urteile')")
    page.wait_for_selector("h1:has-text('Gesetze & Urteile')")
    page.click("button.tab:has-text('Zitat prüfen')")
    page.fill("input[placeholder='§ 823 BGB']", "§ 823 BGB")
    page.click("button[type=submit]:has-text('Prüfen')")
    page.wait_for_selector(".citation-result", timeout=20000)
    cit = page.locator(".citation-result").inner_text()
    check("citation check returns result", "gefunden" in cit.lower() or "kein treffer" in cit.lower(), cit[:120])
    shot(page, "02-zitat")

    # ── Amtliche Gesetze ────────────────────────────────────────────────────
    page.click("button.tab:has-text('Amtliche Gesetze')")
    page.wait_for_selector("input[placeholder*='BGB']", timeout=10000)
    page.fill("input[placeholder*='BGB']", "Grundgesetz")
    page.click("button:has-text('Suchen')")
    page.wait_for_selector(".toc-item:has-text('Grundgesetz')", timeout=60000)
    check("law toc shows Grundgesetz", "Grundgesetz" in page.locator(".toc-list").inner_text())
    shot(page, "03-gesetze")

    # ── Steuerrechner ───────────────────────────────────────────────────────
    page.click("button.nav-item:has-text('Steuerrechner')")
    page.wait_for_selector("h1:has-text('Steuer- & Sozialabgaben-Rechner')")
    page.wait_for_selector("text=GETTSIM", timeout=60000)
    page.wait_for_timeout(1000)
    tax_status = page.locator(".page").inner_text()
    check("GETTSIM status shown", "bereit" in tax_status or "nicht installiert" in tax_status)
    page.fill("input[inputmode='decimal'] >> nth=0", "60000")
    page.click("button[type=submit]:has-text('Berechnen')")
    page.wait_for_selector(".result-banner.ok", timeout=120000)
    banner = page.locator(".result-banner.ok").inner_text()
    check("tax calculation returns net amount", "netto / Jahr" in banner and "€" in banner, banner[:100])
    check("tax contributions table visible", "Krankenversicherung" in page.locator(".tax-result").inner_text())
    shot(page, "04-steuer")

    # ── Website-Check ───────────────────────────────────────────────────────
    page.click("button.nav-item:has-text('Website / Repo-Check')")
    page.wait_for_selector("h1:has-text('Website- & Repository-Check')")
    page.fill("input[placeholder='https://example.de']", "https://example.com")
    page.uncheck(".checkbox-field input[type=checkbox]")
    page.click("button[type=submit]:has-text('Website prüfen')")
    page.wait_for_selector(".report-view", timeout=90000)
    rep = page.locator(".report-view").inner_text()
    check("website report generated", "Website-Prüfbericht" in rep and ("Impressum" in rep or "Findings" in rep), rep[:100])
    check("website findings rendered", page.locator(".finding").count() >= 1)
    shot(page, "05-website-check")

    # ── Prüfberichte ────────────────────────────────────────────────────────
    page.click("button.nav-item:has-text('Prüfberichte')")
    page.wait_for_selector("h1:has-text('Prüfberichte')")
    page.wait_for_selector("table tbody tr", timeout=15000)
    check("reports list has entry", page.locator("table tbody tr").count() >= 1)
    page.locator("table tbody tr").first.click()
    page.wait_for_selector(".report-view", timeout=15000)
    check("report detail opens", "Prüfbericht" in page.locator(".report-view").inner_text())

    # ── Chat ────────────────────────────────────────────────────────────────
    page.click("button.nav-item:has-text('Frag die Daten')")
    page.wait_for_selector("h1:has-text('Chat')")
    check("chat textarea visible", page.locator(".chat-input textarea").is_visible())
    check("chat provider select visible", page.locator(".chat-toolbar select").count() >= 1)
    shot(page, "06-chat")

    # ── Module ──────────────────────────────────────────────────────────────
    page.click("button.nav-item:has-text('Module')")
    page.wait_for_selector("h1:has-text('Module')")
    page.wait_for_selector(".module-card", timeout=15000)
    cards = page.locator(".module-card").count()
    check("four module cards visible", cards == 4, f"cards={cards}")
    mod_text = page.locator(".module-grid").inner_text()
    check("modules listed", all(x in mod_text for x in ("DocuSeal", "Haben", "Probo", "OpenContracts")))
    shot(page, "07-module")

    # ── Einstellungen ───────────────────────────────────────────────────────
    page.click("button.nav-item:has-text('Einstellungen')")
    page.wait_for_selector("h1:has-text('Einstellungen')")
    settings_text = page.locator(".page").inner_text()
    check("settings fields present", all(x in settings_text for x in ("OpenRouter", "Ollama", "Open Legal Data", "GitHub")))
    check("settings no overflow 1440", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"))
    shot(page, "08-einstellungen")

    # ── Mobil (390px) ───────────────────────────────────────────────────────
    page.set_viewport_size({"width": 390, "height": 844})
    check("mobile menu button visible", page.locator(".menu-btn").is_visible())
    page.click(".menu-btn")
    page.wait_for_timeout(400)
    check("mobile sidebar opens", page.locator(".sidebar.open").count() == 1)
    page.click("button.nav-item:has-text('Dashboard')")
    page.wait_for_selector(".stat-grid", timeout=15000)
    page.wait_for_timeout(500)
    check("mobile dashboard no overflow", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"))
    shot(page, "09-mobil-dashboard")
    page.set_viewport_size({"width": 1440, "height": 950})

    real_errors = [e for e in errors if "favicon" not in e.lower()]
    check("no JS/console errors", len(real_errors) == 0, "; ".join(real_errors[:3]))

    browser.close()

passed = sum(1 for _, ok, _ in results if ok)
failed = len(results) - passed
print(f"\nErgebnis: {passed} grün, {failed} rot")
sys.exit(0 if failed == 0 else 1)
