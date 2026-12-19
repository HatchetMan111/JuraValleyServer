# ⚖️ JuraValley

**Ein selbst gehostetes Portal für offene Rechts- und Steuerprojekte** – als Proxmox-LXC-Einzeiler.
JuraValley vereint Rechtsdatenbanken, E-Rechnungs-Prüfung, Steuerrechner, Website-/GitHub-Repo-Checks,
einen Werkzeug-fähigen KI-Chat (OpenRouter + Ollama) und optionale Docker-Module (DocuSeal, Haben, Probo)
in einer einzigen Weboberfläche.

> ⚠️ **Keine Rechts- oder Steuerberatung.** Alle Prüfungen sind automatisierte Vorprüfungen mit Heuristiken
> und KI-Unterstützung. Impressumspflichten, Datenschutz, Lizenzen und steuerliche Fragen können Sonderfälle
> haben – im Zweifel anwaltlich/steuerlich prüfen lassen.

---

## 🚀 One-Liner (auf dem Proxmox-Host, als root)

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/HatchetMan111/JuraValleyServer/main/install/juravalley.sh)"
```

**In der Proxmox-Weboberfläche** (z. B. `https://<proxmox-host>:8006/`): Node/Host auswählen → **Shell** öffnen →
Befehl einfügen und mit Enter starten. Alternativ per SSH als root auf dem Proxmox-Host.

Das Script **(Quelle: [HatchetMan111/JuraValleyServer/install/juravalley.sh](https://github.com/HatchetMan111/JuraValleyServer/blob/main/install/juravalley.sh))**:

1. prüft Community-Scripts (`community-scripts/ProxmoxVE` hat kein JuraValley-Script), wählt einen passenden Storage und prüft den Speicherplatz,
2. lädt das Debian-13-Template, erstellt einen **unprivileged LXC** mit `nesting=1,keyctl=1` (4 vCPU, 8 GB RAM, 40 GB Disk – bei knappem Platz automatisch angepasst –, DHCP, `onboot=1`),
3. installiert Python-venv, Node 22, Java (JRE headless), Docker (optional/non-fatal),
4. lädt den **KoSIT-Validator** (XRechnung 3.0.2) und installiert **GETTSIM** (separates venv, Python ≥ 3.12),
5. baut das React/Vite-Frontend (`npm ci && npm run build`),
6. richtet den systemd-Dienst `juravalley` auf Port **8795** ein,
7. verifiziert `/health`, Frontend und `/api/modules`.

### Interaktiv / nicht-interaktiv

```bash
# interaktiv (fragt CTID, CPU, RAM, Disk, IP, Passwort, Ollama-URL, OpenRouter-Key ab;
# Storage + Disk-Default werden vorher automatisch an den freien Platz angepasst)
bash -c "$(curl -fsSL https://raw.githubusercontent.com/HatchetMan111/JuraValleyServer/main/install/juravalley.sh)"

# nicht-interaktiv, z. B. mit 36 GB Disk (wenn der gewählte Storage weniger frei hat)
CTID=128 CPU=4 RAM=8192 DISK=36 \
OPENROUTER_API_KEY=sk-or-... OLLAMA_URL=http://10.120.1.50:11434 \
bash -c "$(curl -fsSL https://raw.githubusercontent.com/HatchetMan111/JuraValleyServer/main/install/juravalley.sh)" -- --non-interactive
```

> **Speicherplatz:** Der Installer wählt automatisch einen rootdir-Storage (Thin-Pool bevorzugt, wenn er
> die Disk aufnimmt; sonst den Storage mit dem meisten freien Platz) und zeigt die freien GB an.
> **Interaktiv** wird die Disk-Größe (Standard 40 GB) automatisch auf den freien Platz minus 2 GB Host-Reserve
> angepasst; eine zu große Eingabe wird abgelehnt und erneut abgefragt. **Nicht-interaktiv** bricht der Installer
> mit einem `DISK=<verfügbar>`-Hinweis ab (JuraValley selbst belegt nur ca. 4 GB).

### So läuft die Installation für den User (Proxmox-Weboberfläche)

1. `https://<proxmox-host>:8006/` öffnen und anmelden.
2. Links den **Node/Host** auswählen → **Shell** öffnen.
3. Den One-Liner oben einfügen und mit Enter starten.
4. Die Rückfragen mit Enter bestätigen (Defaults):
   - Container-ID: nächste freie ID · CPU-Kerne: `4` · RAM: `8192` MB
   - Storage wird automatisch gewählt; die Disk-Größe passt sich automatisch an den freien Platz an
     (Standard `40` GB; bei knappem Platz z. B. `27` GB auf `local`, 2 GB Host-Reserve bleiben frei)
   - Unprivileged: `j` (Default) · statische IP: leer (DHCP) · Root-Passwort: leer (wird generiert)
   - Ollama-URL / OpenRouter-Key: optional (leer lassen und später in der UI eintragen)
5. Nach ca. 5–20 Minuten (je nach Host-Last; Node-Build, KoSIT, GETTSIM, Docker) steht am Ende die URL
   `http://<CT-IP>:8795` inklusive Statusausgabe.
6. Portal öffnen → **Einstellungen** → OpenRouter-Key / Ollama-URL / optionale Tokens setzen.

> **Hinweis:** Der Container wird mit der nächsten freien CTID angelegt und heißt `juravalley`. Existiert
> bereits ein JuraValley-Container, bietet das Script ein Update an, statt einen zweiten anzulegen.

Optionale Angaben (sonst jederzeit in der UI unter **Einstellungen**):

| Variable | Bedeutung |
|---|---|
| `OLLAMA_URL` | URL einer Ollama-Instanz im LAN, z. B. `http://10.120.1.50:11434` |
| `OPENROUTER_API_KEY` | OpenRouter-API-Key für Cloud-LLM (Chat, Prüf-Bewertungen) |
| `OLDP_API_TOKEN` | Open-Legal-Data-Token (anonym 100/Tag → 1.000/Stunde) |
| `GITHUB_TOKEN` | GitHub-Token (höhere Limits, private Repos) |
| `TARBALL_SRC` | lokales Tarball für Tests/Entwicklung ohne GitHub |

---

## 🧱 Was ist drin?

| Bereich | Quelle / Projekt | Funktion in JuraValley |
|---|---|---|
| **Gesetze & Urteile** | [Open Legal Data](https://de.openlegaldata.io/) (`/api/cases/search/`, `/api/laws/search/`, `/api/citations/validate/`) | Volltextsuche in >400.000 Urteilen und Gesetzesabschnitten, Filter (Gerichtsbarkeit, Entscheidungsart, zitiertes Gesetz), Detailansicht, Zitat-Prüfung |
| **Amtliche Gesetze A–Z** | [gesetze-im-internet.de](https://www.gesetze-im-internet.de/) (`gii-toc.xml` + `xml.zip`) | Gesetzesverzeichnis lokal, Gesetze on demand laden, Abschnitte lesen/filtern (7 Tage Cache) |
| **E-Rechnung** | [KoSIT Validator](https://github.com/itplr-kosit/validator) + XRechnung-Konfiguration | Amtliche Prüfung von XRechnung/ZUGFeRD-XML (UBL/CII) und PDF mit eingebettetem XML; Findings, Prüfschritte, HTML-Bericht |
| **Steuerrechner** | [GETTSIM](https://github.com/ttsim-dev/gettsim) (AGPL-3.0) | Einkommensteuer + Sozialversicherungsbeiträge für Beispielhaushalte (ledig/verheiratet, Kinder, Kapitalerträge), separate venv |
| **Website-Check** | eigener Crawler (statisch, httpx + BeautifulSoup) | Impressum (§ 5 DDG), Datenschutz (Art. 13 DSGVO), Tracker, Cookies (§ 25 TDDDG), HTTPS/Mixed Content, AGB/Widerruf bei Shop-Indiz, optionale KI-Bewertung |
| **GitHub-Repo-Check** | GitHub API + npm/PyPI/crates.io/Packagist | Lizenz (SPDX + LICENSE-Datei), Copyleft-Pflichten (AGPL § 13, GPL), Abhängigkeitslizenzen, Secret-Muster/verdächtige Dateien, Website-Bezug, optionale KI-Bewertung |
| **Frag die Daten (Chat)** | OpenRouter oder Ollama (OpenAI-kompatible API) | Werkzeug-Agent mit 12 Tools: Urteile/Gesetze suchen & lesen, Zitate prüfen, GII-Gesetze, Website-/Repo-Check starten, Berichte lesen, GETTSIM rechnen, Modul-Status; Chatverlauf in SQLite |
| **Module (Docker)** | DocuSeal, Haben, Probo; OpenContracts extern | Ein-Klick-Installation/Start/Stop/Logs für DocuSeal (3010), Haben (Domain + 80/443), Probo (8088, experimentell); OpenContracts als externer Link |
| **Prüfberichte** | SQLite | Archiv aller Website-/Repo-Berichte mit Score, Risikostufe, Findings, KI-Einschätzung, Markdown-Export |

### Chat-Werkzeuge des Agenten

`search_cases`, `get_case`, `search_laws`, `get_law`, `validate_citation`, `search_law_toc`, `get_law_gii`,
`run_website_check`, `run_repo_check`, `get_report`, `tax_calculate`, `module_status`

Der Agent ist angewiesen, Fakten über Werkzeuge zu belegen, Quellen zu zitieren (Gericht/Datum/Aktenzeichen/ECLI,
Gesetz/§, Berichts-ID) und bei Fehlern (z. B. Rate-Limit) offen zu berichten.

---

## 🖥️ Oberfläche

- **Dashboard** – Kennzahlen, Dienststatus (KoSIT, GETTSIM, Docker, LLM-Provider), Modulübersicht, letzte Berichte
- **Gesetze & Urteile** – Tabs: Urteile, Gesetzessuche, Amtliche Gesetze, Zitat prüfen
- **E-Rechnung** – Drag-&-Drop-Upload, Validierungsergebnis, Fehler/Warnungen/Hinweise, HTML-Bericht
- **Steuerrechner** – Eingabeformular + Ergebnisaufschlüsselung (Einkommensteuer inkl. Soli, KV/PV/RV/AV, Netto)
- **Website / Repo-Check** – zwei Formulare, direktes Prüfergebnis mit Findings, Score, Details
- **Prüfberichte** – Archiv mit Filter, Detailansicht, „Im Chat besprechen“
- **Frag die Daten** – Chat mit Sitzungen, Provider-/Modellwahl (OpenRouter/Ollama/auto), Werkzeug-Trace
- **Module** – Karten mit Status, Installieren/Stoppen/Neustart/Entfernen, Logs, Extern-URL
- **Einstellungen** – OpenRouter-Key + Modellliste, Ollama-URL + Modelle, OLDP-Token, GitHub-Token (Secrets maskiert)

Design: dunkles „Law & Gold“-Theme (Systemschriften, keine externen Fonts/CDNs → DSGVO-freundlich), responsiv.

---

## 🏗️ Architektur

```
JuraValley/
├── install/juravalley.sh        # Proxmox-One-Liner-Installer (erzeugt In-Container-Setup)
├── deploy/juravalley.service    # systemd-Unit (Quelle der Wahrheit)
├── app/                         # FastAPI-Backend
│   ├── main.py                  # API-Routen + SPA-Auslieferung
│   ├── config.py / db.py / settings.py
│   ├── legal.py                 # Open Legal Data + gesetze-im-internet.de
│   ├── einvoice.py              # KoSIT-Validator-Wrapper (auch ZUGFeRD-PDF)
│   ├── taxcalc.py / gettsim_worker.py  # GETTSIM im separaten venv
│   ├── providers.py / chat.py   # OpenRouter/Ollama + Werkzeug-Agent
│   ├── modules.py               # Docker-Module + Extern-URLs
│   └── checks/                  # Website-/Repo-Prüfungen + Scoring + LLM
├── web/                         # React 19 + Vite 8 Frontend (dist wird im CT gebaut)
├── tests/                       # pytest (53 Tests)
├── harness/run.sh               # Mock-Harness für den Installer (136 Checks)
├── harness/ui_qa.py             # Playwright-UI-QA (Desktop + Mobil, 22 Checks)
├── LICENSE                      # AGPL-3.0
└── README.md
```

**Laufzeit im Container**

| Pfad | Inhalt |
|---|---|
| `/opt/juravalley/app`, `/web`, `/deploy` | Code (root-owned, vom Dienst gelesen) |
| `/opt/juravalley/.venv` | Python-Backend-venv |
| `/opt/juravalley/gettsim-venv` | separates GETTSIM-venv (Python 3.12–3.14) |
| `/opt/juravalley/kosit` | `validator-*-standalone.jar` + `xrechnung/` (scenarios.xml, Ressourcen) |
| `/var/lib/juravalley` | **Daten**: `juravalley.db` (SQLite/WAL), `einvoice/`, `laws/`, `tmp/`, `modules/` |
| `/etc/juravalley/juravalley.env` | Secrets/Public-Host (`chmod 600`, root) |
| `/var/log/juravalley-setup.log` | Installations-Log |

Der Dienst `juravalley` läuft als Systemuser `juravalley` (nicht root), `ProtectSystem=full`, `NoNewPrivileges`,
`PrivateTmp`. Für die optionalen Docker-Module ist der User in der Gruppe `docker` (Docker-Socket = root-äquivalent –
nur vertrauenswürdige Nutzer im LAN!).

---

## 📊 Ressourcen

| Lastprofil | vCPU | RAM | Disk |
|---|---|---|---|
| Standard (empfohlen): Portal + KoSIT + GETTSIM + 1–2 leichte Module | 4 | 8192 MB | 40 GB |
| Nur Portal + KoSIT + GETTSIM (ohne Docker-Module) | 2 | 4096 MB | 16–20 GB |
| Mit Haben/Probo gleichzeitig + weiteren Diensten | 6–8 | 12–16 GB | 60–80 GB |

- Backend + KoSIT + GETTSIM brauchen im Leerlauf ~300–500 MB RAM; ein GETTSIM-Lauf ~5–10 s (Import von JAX/Pandas) und ~500 MB Spitze.
- Docker-Module: DocuSeal ~0,5 GB, Haben ~1–2 GB, Probo ~1,5–2,5 GB (jeweils inkl. Postgres).
- Ollama läuft **nicht** im Container (bestehende LAN-Instanz wird angebunden); OpenRouter ist Cloud.

---

## 📦 Optionale Module

| Modul | Status | Port | Hinweis |
|---|---|---|---|
| **DocuSeal** | installierbar | 3010 | E-Signatur/Formulare; Compose: DocuSeal + Postgres 17; erster Account in der UI |
| **Haben** | installierbar (Beta/experimentell) | 80/443 | Self-hosted Buchhaltung (ELSTER, DATEV, ZUGFeRD). Braucht eine **eigene Domain**, die auf den CT zeigt; Caddy holt TLS. Einrichtungscode steht im Modul-Log. |
| **Probo** | installierbar (experimentell) | 8088 | GRC/DSGVO-Plattform; vorgbautes Image `artifact.probo.inc/probo/probo` + Postgres 18 + SeaweedFS + Headless-Chrome. Falls der Start scheitert: Logs öffnen und Modul entfernen. |
| **OpenContracts** | nur extern | – | Schwergewicht (Django/Postgres/Redis/Vektor/Embeddings, Build aus Quellcode, ≥ 8 GB RAM). Extern betreiben und unter „Extern-URL“ verknüpfen. |

- Installationen laufen im Hintergrund (Image-Pull); die Modulkarte aktualisiert sich automatisch.
- „Entfernen“ macht `docker compose down` und **löscht keine Datenbände**.
- Haben/Probo sind experimentell markiert – vor produktivem Einsatz Testdaten und Backups nutzen.
- Wenn Docker im Installationslauf nicht eingerichtet werden konnte (`DOCKER_OK=0`), bleibt die Kern-App voll
  funktionsfähig; die Modulkarten zeigen „nicht verfügbar“.

---

## 🔑 Einstellungen nach der Installation

1. `http://<CT-IP>:8795` öffnen.
2. **Einstellungen**:
   - **OpenRouter**: API-Key eintragen, „Verbindung testen & Modelle laden“, Modell wählen (z. B. `openai/gpt-4o-mini`).
   - **Ollama (LAN)**: URL eintragen (z. B. `http://10.120.1.50:11434`), „Ollama-Verbindung testen“, Modell wählen.
   - **Open Legal Data**: optional kostenloses Token erstellen (100/Tag → 1.000/Stunde).
   - **GitHub**: optional Token für höhere Limits/private Repos.
3. Secrets werden in SQLite (`/var/lib/juravalley/juravalley.db`) gespeichert und nur maskiert angezeigt;
   ENV-Werte aus `/etc/juravalley/juravalley.env` dienen als Startwerte.

> **Hinweis OpenRouter/Ollama:** Ohne konfiguriertes LLM funktionieren Rechtsdaten, KoSIT, GETTSIM und die
> deterministischen Prüfungen vollständig; nur Chat und KI-Bewertungen melden dann einen Hinweis.

---

## 🔄 Update & Status

```bash
# Update (Code, Python-Deps, Frontend-Build, KoSIT-Konfiguration; Daten/Secrets/venvs bleiben)
bash -c "$(curl -fsSL https://raw.githubusercontent.com/HatchetMan111/JuraValleyServer/main/install/juravalley.sh)" -- --update

# Status (CT, IP, Service, Health, Versionen)
bash -c "$(curl -fsSL https://raw.githubusercontent.com/HatchetMan111/JuraValleyServer/main/install/juravalley.sh)" -- --status
```

Alternativ direkt auf dem Host mit lokalem Skript: `bash install/juravalley.sh --update` bzw. `--status`.
`--update` findet den Container über den Hostname `juravalley` (oder `CTID=…`).

### Deinstallieren

```bash
pct stop <CTID> && pct destroy <CTID>
# Danach ggf. Modul-Datenbände aufräumen (Docker-Volumes der Module) und Backups löschen.
```

### Backup

Alles Wichtige liegt in `/var/lib/juravalley` (SQLite-DB, Reports, Modul-Compose-Dateien) und
`/etc/juravalley/juravalley.env`. Beispiel:

```bash
pct exec <CTID> -- tar czf /root/juravalley-backup.tar.gz /var/lib/juravalley /etc/juravalley
pct pull <CTID> /root/juravalley-backup.tar.gz ./juravalley-backup.tar.gz
```

Vor Updates/Modul-Installationen empfiehlt sich ein Proxmox-Snapshot (`pct snapshot <CTID> pre-update`).

---

## ✅ Verifiziert (Stand 19.12.2026)

| Prüfung | Ergebnis |
|---|---|
| Backend-Tests (`pytest`) | 53/53 grün |
| Installer-Harness (Mock-Proxmox, inkl. interaktiver Abläufe) | 136/136 grün |
| Playwright-UI-QA (Desktop 1440 px + Mobil 390 px) | 22/22 grün, keine JS-Fehler |
| Echter Proxmox-Lauf (interaktiv, Default-Antworten, `local:27`) | ✔ Installation, Dienst, `/health`, `onboot: 1` |
| Echter Proxmox-Lauf per **GitHub-One-Liner** | ✔ (gleiche Strecke wie in der Proxmox-UI-Shell) |
| `--update` & Reboot-Test | ✔ Daten/Reports persistent, Dienst nach ~20 s aktiv |
| KoSIT-Validator 1.6.3 (XRechnung) | ✔ gültige/ungültige E-Rechnung, ZUGFeRD-PDF |
| GETTSIM 1.4.0 | ✔ Beispielrechnung (60.000 € Single → 37.500 € netto/Jahr) |
| Website- & GitHub-Repo-Check | ✔ Live-Berichte erzeugt (Score/Risiko/Findings) |
| DocuSeal-Modul (Docker) | ✔ live installiert, erreichbar auf Port 3010 |
| OpenRouter/Ollama-Chat | ⚠ nicht live getestet (Keys/URL nötig; UI + Agent-Tests gemockt) |
| Haben / Probo / OpenContracts | ⚠ Haben/Probo implementiert, nicht live getestet; OpenContracts nur extern |

## 🧪 Entwicklung & Tests

```bash
# Backend-Tests (53 Tests; FastAPI TestClient + gemockte Provider/Netzwerk)
python3 -m venv .venv && .venv/bin/pip install -r app/requirements.txt pytest
.venv/bin/python -m pytest -q

# Frontend bauen
cd web && npm ci && npm run build

# Installer-Syntax + Lint
bash -n install/juravalley.sh && shellcheck -S warning install/juravalley.sh

# Mock-Harness (Installation/Update/Status gegen gemockte Proxmox-Umgebung)
bash harness/run.sh

# UI-QA gegen eine laufende Instanz (Playwright, Desktop 1440px + Mobil 390px)
python3 harness/ui_qa.py http://10.0.0.5:8795   # Screenshots in /tmp/jv-shots/

# Lokale Smoke-Tests (KoSIT / GETTSIM / Checks) – siehe scripts/README oder:
JURAVALLEY_DATA_DIR=/tmp/jv JURAVALLEY_KOSIT_DIR=/pfad/kosit \
JURAVALLEY_GETTSIM_PY=/pfad/gettsim-venv/bin/python .venv/bin/python -m pytest -q
```

Lokaler Entwicklungsstart:

```bash
# Backend (mit Testdaten-Verzeichnis)
JURAVALLEY_DATA_DIR=/tmp/jv-data JURAVALLEY_WEB_DIR=web/dist .venv/bin/uvicorn app.main:app --port 8795
# Frontend-Dev-Server mit Proxy auf 8795
cd web && npm run dev
```

---

## 🔐 Sicherheit & Stolpersteine

- **LAN-only:** Die UI hat keinen Login (bewusste Entscheidung). Nicht direkt ins Internet stellen; falls nötig,
  Reverse Proxy mit Auth (z. B. Caddy basic_auth/Authelia) davor.
- **Docker im LXC:** benötigt `nesting=1,keyctl=1`; der Dienstuser ist in der Gruppe `docker` (root-äquivalent im CT).
- **DocuSeal-Modul:** erster Start braucht ~1–2 Minuten (Postgres-Initialisierung); die Healthcheck-Wartezeit ist
  entsprechend großzügig (`start_period: 90s`). Danach ist die Weboberfläche unter `http://<CT-IP>:3010` erreichbar.
- **Haben/Probo:** Docker-Module sind implementiert, aber nicht im Live-Test verifiziert (Haben braucht Domain + 80/443).
- **KoSIT:** validiert offline; nur XML-Dateien werden lokal verarbeitet (max. 15 MB).
- **Open Legal Data:** anonym 100 Anfragen/Tag; JuraValley cached Suchergebnisse (30–60 min) und empfiehlt Token.
- **GitHub:** ohne Token 60 API-Anfragen/Stunde; bei Rate-Limit klare Meldung.
- **GETTSIM:** vereinfachtes Modell (Standardhaushalt, Alter 35, gesetzliche KV); keine individuelle Steuererklärung.
- **Website-Check:** statisch (kein JS-Rendering) – Consent-Banner-Verhalten und dynamisch geladene Tracker
  können abweichen; Findings sind Hinweise, keine Rechtsberatung.
- **Haben:** benötigt Domain + Ports 80/443; der CT-Port 8795 bleibt frei. Bei DHCP kann sich die IP ändern –
  für dauerhafte Modul-URLs statische IP empfehlen.
- **Zeitzone:** Installer setzt `Europe/Berlin`.

---

## 📜 Lizenzen & Danksagung

- **JuraValley** steht unter **AGPL-3.0** (siehe [LICENSE](LICENSE)).
- **GETTSIM** (ttsim-dev/gettsim, AGPL-3.0): `app/gettsim_worker.py` orientiert sich am offiziellen Tutorial
  (`docs/tutorials/simple_example.ipynb`) und nutzt das Paket aus einem separaten venv.
- **KoSIT Validator** (Apache-2.0) und **XRechnung-Konfiguration** (KoSIT) werden als Releases von GitHub geladen.
- **Open Legal Data** (Daten ODbL, API kostenlos) liefert Urteile, Gesetze und Zitat-Prüfung.
- **gesetze-im-internet.de** (Bundesministerium der Justiz) liefert amtliche Gesetzestexte.
- **DocuSeal**, **Haben**, **Probo**, **OpenContracts** werden bei Bedarf als eigenständige Upstream-Container
  geladen und behalten ihre jeweiligen Lizenzen.
