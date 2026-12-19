#!/usr/bin/env bash
# =============================================================================
#  JuraValley – Proxmox VE One-Liner Installer (Community-Scripts-Stil)
#  Repo:   https://github.com/HatchetMan111/JuraValleyServer
#  Zweck:  Erstellt einen LXC-Container (Debian 13), installiert JuraValley
#          (FastAPI + React/Vite, KoSIT-Validator, GETTSIM, Docker für optionale
#          Module), richtet systemd ein und verifiziert die Web-UI.
#  Aufruf (auf dem Proxmox-Host, als root):
#      bash juravalley.sh [--update] [--status] [--debug] [--non-interactive]
#  Nicht-interaktiv (Automation):
#      CTID=150 CPU=4 RAM=8192 DISK=40 bash juravalley.sh --non-interactive
#  Lokales Tarball (Entwicklung/Test ohne GitHub): TARBALL_SRC=/pfad/juravalley.tar.gz
#  Optionale Angaben (sonst später in der UI unter Einstellungen):
#      OPENROUTER_API_KEY=... OLLAMA_URL=http://10.120.1.x:11434 \
#      OLDP_API_TOKEN=... GITHUB_TOKEN=... bash juravalley.sh
# =============================================================================
set -Eeuo pipefail

APP_NAME="JuraValley"
APP_SLUG="juravalley"
APP_PORT="8795"
REPO_URL="https://github.com/HatchetMan111/JuraValleyServer"
REPO_BRANCH="main"
TARBALL_URL="${TARBALL_URL:-https://github.com/HatchetMan111/JuraValleyServer/archive/refs/heads/${REPO_BRANCH}.tar.gz}"
TARBALL_SRC="${TARBALL_SRC:-}"
# shellcheck disable=SC2034  # wird im In-Container-Setup-Script verwendet
INSTALL_DIR="/opt/juravalley"
SERVICE_NAME="juravalley"
HEALTH_PATH="/health"

# ── Defaults (per Umgebungsvariable überschreibbar) ─────────────────────────
DEFAULT_CPU=4
DEFAULT_RAM=8192
DEFAULT_DISK=40
DEFAULT_BRIDGE="vmbr0"
DEFAULT_OS="debian"
DEFAULT_OS_VERSION="13"

# ── Zustand ─────────────────────────────────────────────────────────────────
CTID="${CTID:-}"
CPU="${CPU:-$DEFAULT_CPU}"
RAM="${RAM:-$DEFAULT_RAM}"
DISK="${DISK:-$DEFAULT_DISK}"
UNPRIV="${UNPRIV:-1}"
BRIDGE="${BRIDGE:-$DEFAULT_BRIDGE}"
STATIC_IP="${STATIC_IP:-}"
GATEWAY="${GATEWAY:-}"
CT_PASSWORD="${CT_PASSWORD:-}"
OPENROUTER_API_KEY="${OPENROUTER_API_KEY:-}"
OLLAMA_URL="${OLLAMA_URL:-}"
OLDP_API_TOKEN="${OLDP_API_TOKEN:-}"
GITHUB_TOKEN="${GITHUB_TOKEN:-}"
STORAGE="${STORAGE:-}"
TEMPLATE_VOLID=""
CT_IP=""
NON_INTERACTIVE=0
ACTION="install"
CURRENT_STAGE="Initialisierung"
TMP_DIR=""

# ── Ausgabe ─────────────────────────────────────────────────────────────────
if [[ -t 1 ]]; then
  GN=$'\033[1;32m'; YW=$'\033[1;33m'; RD=$'\033[1;31m'
  BL=$'\033[1;34m'; CL=$'\033[0m'
else
  GN=""; YW=""; RD=""; BL=""; CL=""
fi
msg_info() { printf '%s[INFO]%s %s\n' "$BL" "$CL" "$*"; }
msg_ok()   { printf '%s[ OK ]%s %s\n' "$GN" "$CL" "$*"; }
msg_warn() { printf '%s[WARN]%s %s\n' "$YW" "$CL" "$*"; }
msg_err()  { printf '%s[FAIL]%s %s\n' "$RD" "$CL" "$*" >&2; }
header()   { printf '\n%s━━ %s ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━%s\n' "$BL" "$*" "$CL"; }

on_error() {
  local exit_code=$1 line=$2 cmd=$3
  {
    printf '\n==================== FEHLER ====================\n'
    printf 'Exit-Code : %s\n' "$exit_code"
    printf 'Zeile     : %s\n' "$line"
    printf 'Befehl    : %s\n' "$cmd"
    printf 'Phase     : %s\n' "$CURRENT_STAGE"
    printf 'CTID      : %s\n' "${CTID:-<noch nicht gesetzt>}"
    printf '================================================\n'
    printf 'Komplette Ausgabe steht oben. Für vollen Trace erneut mit --debug starten.\n'
  } >&2
  cleanup_tmp
}
trap 'on_error "$?" "$LINENO" "$BASH_COMMAND"' ERR

cleanup_tmp() {
  [[ -n "${TMP_DIR:-}" && -d "$TMP_DIR" ]] && rm -rf "$TMP_DIR"
  return 0
}

usage() {
  cat <<EOF
${APP_NAME}-Installer für Proxmox VE

  bash $0 [Optionen]

Optionen:
  --update           Vorhandene Installation aktualisieren (Code, Abhängigkeiten, Frontend)
  --status           Status der Installation anzeigen
  --debug            Bash-Trace (set -x) für vollständige Fehlersuche
  --non-interactive  Keine Rückfragen, Defaults + Umgebungsvariablen verwenden
  -h, --help         Diese Hilfe

Hinweis: Ohne STORAGE/DISK wird automatisch ein passender rootdir-Storage gewählt
         (Thin-Pool bevorzugt) und die Disk-Größe interaktiv an den freien Platz
         angepasst (Standard 40 GB, 2 GB Host-Reserve).

Umgebungsvariablen: CTID CPU RAM DISK UNPRIV BRIDGE STATIC_IP GATEWAY
                    STORAGE CT_PASSWORD TARBALL_SRC TARBALL_URL
                    OPENROUTER_API_KEY OLLAMA_URL OLDP_API_TOKEN GITHUB_TOKEN
EOF
}

# ── Argumente ───────────────────────────────────────────────────────────────
while (($#)); do
  case "$1" in
    --update)          ACTION="update" ;;
    --status)          ACTION="status" ;;
    --debug|-x)        set -x ;;
    --non-interactive) NON_INTERACTIVE=1 ;;
    -h|--help)         usage; exit 0 ;;
    *)                 msg_err "Unbekannte Option: $1"; usage; exit 1 ;;
  esac
  shift
done

require_root() {
  [[ ${EUID:-$(id -u)} -eq 0 ]] || {
    msg_err "Bitte als root ausführen (Proxmox-Shell oder sudo -i)."
    exit 1
  }
  command -v pct >/dev/null || {
    msg_err "pct nicht gefunden – läuft das auf einem Proxmox-VE-Host?"
    exit 1
  }
}

# ── Interaktion ─────────────────────────────────────────────────────────────
ask() { # <prompt> <default> <zielvariable>
  local prompt=$1 default=$2 __var=$3 answer=""
  if ((NON_INTERACTIVE)); then
    printf -v "$__var" '%s' "$default"
    return
  fi
  if [[ -n "$default" ]]; then
    read -erp "${prompt} [${default}]: " answer
  else
    read -erp "${prompt}: " answer
  fi
  printf -v "$__var" '%s' "${answer:-$default}"
}

ask_yes_no() { # <prompt> <default: y|n>
  local prompt=$1 default=${2:-n} answer=""
  if ((NON_INTERACTIVE)); then
    [[ "$default" == "y" ]]
    return
  fi
  read -r -p "${prompt} [j/N]: " answer
  answer=${answer:-$default}
  [[ "$answer" =~ ^[jJyY]$ ]]
}

ask_secret() { # <prompt> <zielvariable>
  local prompt=$1 __var=$2 answer=""
  if ((NON_INTERACTIVE)); then
    return
  fi
  read -rsp "${prompt}: " answer || true
  echo >&2
  printf -v "$__var" '%s' "$answer"
}

# ── Validierung ─────────────────────────────────────────────────────────────
next_free_id() {
  local id
  id=$(pvesh get /cluster/nextid --output-format json 2>/dev/null | tr -d '"' || true)
  [[ "$id" =~ ^[0-9]+$ ]] || id=100
  while pct status "$id" &>/dev/null || qm status "$id" &>/dev/null; do
    ((id++))
  done
  printf '%s\n' "$id"
}

validate_ctid() {
  local id=$1
  [[ "$id" =~ ^[0-9]+$ ]] || { msg_err "CTID muss numerisch sein."; return 1; }
  ((id >= 100 && id <= 999999999)) || {
    msg_err "CTID muss zwischen 100 und 999999999 liegen."
    return 1
  }
  if pct status "$id" &>/dev/null || qm status "$id" &>/dev/null; then
    msg_err "ID $id ist bereits belegt (CT oder VM)."
    return 1
  fi
  return 0
}

find_ct_id() {
  pct list 2>/dev/null | awk -v h="$APP_SLUG" 'NR>1 && $3==h {print $1; exit}'
}

ct_is_ours() {
  local id=$1 h
  h=$(pct config "$id" 2>/dev/null | awk -F': ' '/^hostname/ {print $2; exit}' | tr -d '\r')
  [[ "$h" == "$APP_SLUG" ]]
}

# ── Storage: passenden rootdir-Storage wählen (Thin-Pool bevorzugt) ─────────
storage_avail_kb() { # <storage> → freie KiB laut pvesm status --content rootdir
  pvesm status --content rootdir 2>/dev/null \
    | awk -v s="$1" 'NR>1 && $1==s {print $(NF-1); exit}'
}

active_rootdir_storages() { # Ausgabe: Name Typ Verfügbar-KiB
  pvesm status --content rootdir 2>/dev/null \
    | awk 'NR>1 && $3=="active" && $2 ~ /^(lvmthin|zfspool|btrfs|dir|lvm)$/ {print $1, $2, $(NF-1)}'
}

select_storage() {
  if [[ -n "$STORAGE" ]]; then
    pvesm status --content rootdir 2>/dev/null | awk 'NR>1 {print $1}' \
      | grep -qx "$STORAGE" || {
        msg_err "Storage '$STORAGE' existiert nicht oder unterstützt kein rootdir."
        exit 1
      }
    return
  fi

  local name type avail_kb best="" best_kb=-1
  local need_kb=$(( DISK * 1024 * 1024 ))
  local -a thin_ok=() other_ok=() thin_all=() other_all=() any_all=()
  while read -r name type avail_kb; do
    [[ -n "$name" ]] || continue
    [[ "$avail_kb" =~ ^[0-9]+$ ]] || avail_kb=0
    any_all+=("$name")
    case "$type" in
      lvmthin|zfspool|btrfs)
        thin_all+=("$name")
        if (( avail_kb >= need_kb )); then thin_ok+=("$name"); fi
        ;;
      *)
        other_all+=("$name")
        if (( avail_kb >= need_kb )); then other_ok+=("$name"); fi
        ;;
    esac
  done < <(active_rootdir_storages)

  if ((${#thin_ok[@]})); then
    STORAGE="${thin_ok[0]}"
    msg_info "Storage automatisch gewählt: ${STORAGE} (Thin-Pool, ~$(( $(storage_avail_kb "$STORAGE") / 1024 / 1024 )) GB frei)"
  elif ((${#other_ok[@]})); then
    STORAGE="${other_ok[0]}"
    if ((${#thin_all[@]} == 0)); then
      msg_warn "Kein Thin-Pool verfügbar – nutze '${STORAGE}' (~$(( $(storage_avail_kb "$STORAGE") / 1024 / 1024 )) GB frei)."
    else
      msg_warn "Thin-Pool zu klein für ${DISK} GB – nutze '${STORAGE}' (~$(( $(storage_avail_kb "$STORAGE") / 1024 / 1024 )) GB frei)."
    fi
  elif ((${#any_all[@]})); then
    # Kein Storage hat genug Platz für DISK: den mit dem meisten freien Platz wählen.
    for name in "${any_all[@]}"; do
      avail_kb=$(storage_avail_kb "$name")
      [[ "$avail_kb" =~ ^[0-9]+$ ]] || avail_kb=0
      if (( avail_kb > best_kb )); then
        best_kb=$avail_kb
        best=$name
      fi
    done
    STORAGE="$best"
    msg_warn "Kein Storage hat ${DISK} GB frei – nutze '${STORAGE}' mit dem meisten Platz (~$(( best_kb / 1024 / 1024 )) GB frei)."
  else
    msg_err "Kein Storage mit rootdir-Unterstützung gefunden."
    exit 1
  fi
}

check_storage_space() {
  local avail_kb
  avail_kb=$(storage_avail_kb "$STORAGE")
  if [[ "$avail_kb" =~ ^[0-9]+$ ]] && (( avail_kb > 0 )); then
    local need_kb=$(( DISK * 1024 * 1024 ))
    local avail_gb=$(( avail_kb / 1024 / 1024 ))
    if (( need_kb > avail_kb )); then
      msg_err "Nicht genug Platz in ${STORAGE}: ${DISK} GB angefordert, aber nur ~${avail_gb} GB frei."
      msg_err "Bitte mit kleinerem DISK starten (z. B. DISK=${avail_gb}) oder Platz freiräumen."
      exit 1
    fi
    msg_info "Speicherplatz geprüft: ${DISK} GB benötigt, ~${avail_gb} GB frei in ${STORAGE}"
  fi
}

# ── Template ────────────────────────────────────────────────────────────────
select_template() {
  CURRENT_STAGE="Template"
  msg_info "Aktualisiere Template-Liste (pveam update)"
  pveam update >/dev/null

  local tpl host_arch
  case "$(uname -m)" in
    x86_64|amd64)  host_arch="amd64" ;;
    aarch64|arm64) host_arch="arm64" ;;
    *)             host_arch=$(dpkg --print-architecture 2>/dev/null || echo "amd64") ;;
  esac
  tpl=$(pveam available --section system 2>/dev/null \
    | awk -v p="^${DEFAULT_OS}-${DEFAULT_OS_VERSION}-standard_" -v a="_${host_arch}" \
        '$2 ~ p && index($2, a) {print $2}' \
    | sort -V | tail -n1)
  [[ -n "$tpl" ]] || {
    msg_err "Kein Template ${DEFAULT_OS}-${DEFAULT_OS_VERSION}-standard für ${host_arch} verfügbar."
    exit 1
  }

  msg_info "Lade Template ${tpl}"
  pveam download local "$tpl" >/dev/null 2>&1 || true

  TEMPLATE_VOLID=$(pveam list local 2>/dev/null | awk '{print $1}' \
    | grep -F "$tpl" | head -n1 || true)
  [[ -n "$TEMPLATE_VOLID" ]] || {
    msg_err "Template ${tpl} wurde nicht in 'local' gefunden."
    exit 1
  }
  msg_ok "Template: ${TEMPLATE_VOLID}"
}

# ── Container ───────────────────────────────────────────────────────────────
create_container() {
  CURRENT_STAGE="Container-Erstellung"
  local net="name=eth0,bridge=${BRIDGE}"
  if [[ -n "$STATIC_IP" ]]; then
    net+=",ip=${STATIC_IP}"
    [[ -n "$GATEWAY" ]] && net+=",gw=${GATEWAY}"
  else
    net+=",ip=dhcp"
  fi
  local -a args=(
    "$CTID" "$TEMPLATE_VOLID"
    --hostname "$APP_SLUG"
    --cores "$CPU"
    --memory "$RAM"
    --swap "$RAM"
    --rootfs "${STORAGE}:${DISK}"
    --net0 "$net"
    --unprivileged "$UNPRIV"
    --features "nesting=1,keyctl=1"
    --onboot 1
    --start 1
    --description "${APP_NAME} – ${REPO_URL}"
  )
  [[ -n "$CT_PASSWORD" ]] && args+=(--password "$CT_PASSWORD")

  msg_info "Erstelle Container ${CTID}: ${CPU} vCPU, ${RAM} MB RAM, ${DISK} GB Disk, ${STORAGE}"
  pct create "${args[@]}"
  pct set "$CTID" --onboot 1 >/dev/null 2>&1 || msg_warn "onboot konnte nicht explizit gesetzt werden."
  msg_ok "Container ${CTID} erstellt und gestartet (Autostart aktiv)"
}

wait_for_container() {
  CURRENT_STAGE="Container-Start"
  local i
  for ((i = 1; i <= 60; i++)); do
    pct status "$CTID" 2>/dev/null | grep -q running && break
    sleep 1
  done
  pct status "$CTID" 2>/dev/null | grep -q running || {
    msg_err "Container ${CTID} läuft nach 60 s nicht."
    exit 1
  }

  for ((i = 1; i <= 90; i++)); do
    CT_IP=$(pct exec "$CTID" -- ip -4 -o addr show dev eth0 2>/dev/null \
      | awk '{print $4}' | cut -d/ -f1 | head -n1 || true)
    [[ -n "$CT_IP" ]] && break
    sleep 1
  done
  [[ -n "$CT_IP" ]] || {
    msg_err "Container ${CTID} hat keine IPv4-Adresse erhalten."
    pct exec "$CTID" -- ip addr || true
    exit 1
  }
  msg_ok "Container-IP: ${CT_IP}"
}

# ── In-Container-Setup (idempotent) ─────────────────────────────────────────
write_inner_script() {
  cat > "$TMP_DIR/setup-inner.sh" <<'INNEREOF'
#!/usr/bin/env bash
# =============================================================================
# JuraValley – In-Container-Setup (idempotent, safe für Installation & Update)
# Variablen via env: PORT, TARBALL_URL, SETUP_MODE, LOCAL_TARBALL, PUBLIC_HOST,
#                    OPENROUTER_API_KEY, OLLAMA_URL, OLDP_API_TOKEN, GITHUB_TOKEN
# =============================================================================
set -Eeuo pipefail
trap 'echo "✘ Setup-Fehler: exit $? in Zeile $LINENO: $BASH_COMMAND" >&2' ERR
export DEBIAN_FRONTEND=noninteractive
export LC_ALL=C

err() { echo "✘ $1" >&2; }
die() { err "$1"; exit 1; }
ok()  { echo "✔ $1"; }

: "${PORT:=8795}"
: "${TARBALL_URL:?TARBALL_URL fehlt (env)}"
: "${SETUP_MODE:=install}"
: "${LOCAL_TARBALL:=0}"
: "${PUBLIC_HOST:=127.0.0.1}"
: "${OPENROUTER_API_KEY:=}"
: "${OLLAMA_URL:=}"
: "${OLDP_API_TOKEN:=}"
: "${GITHUB_TOKEN:=}"

INSTALL_DIR="/opt/juravalley"
DATA_DIR="/var/lib/juravalley"
KOSIT_DIR="$INSTALL_DIR/kosit"
GETTSIM_VENV="$INSTALL_DIR/gettsim-venv"
ENV_DIR="/etc/juravalley"
ENV_FILE="$ENV_DIR/juravalley.env"
DOCKER_OK=0
GETTSIM_VERSION="0"
KOSIT_VERSION="unbekannt"
ENV_CREATED=0

echo ">>> Pakete installieren (Python, Java, Node, Werkzeuge) ..."
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  python3 python3-venv python3-pip curl ca-certificates git unzip openssl jq \
  iproute2 tzdata tar gzip default-jre-headless >/dev/null

timedatectl set-timezone Europe/Berlin >/dev/null 2>&1 || true

PY_VER=$(python3 -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])')
echo "    Python ${PY_VER}"
python3 - <<'PYCHK' || die "Python >= 3.11 nötig (Debian 13)."
import sys
raise SystemExit(0 if sys.version_info >= (3, 11) else 1)
PYCHK

node_major() {
  local v=""
  v=$(node -v 2>/dev/null || true)
  v="${v#v}"
  echo "${v%%.*}"
}
NODE_MAJOR="$(node_major)"
if ! [[ "$NODE_MAJOR" =~ ^[0-9]+$ ]] || (( NODE_MAJOR < 20 )); then
  echo ">>> Installiere Node.js 22 von NodeSource (für den React/Vite-Build) ..."
  curl -fsSL --retry 3 "https://deb.nodesource.com/setup_22.x" -o /tmp/nodesource-setup.sh
  bash /tmp/nodesource-setup.sh >/dev/null
  apt-get install -y -qq --no-install-recommends nodejs >/dev/null
  rm -f /tmp/nodesource-setup.sh
  NODE_MAJOR="$(node_major)"
  if ! [[ "$NODE_MAJOR" =~ ^[0-9]+$ ]] || (( NODE_MAJOR < 20 )); then
    die "Node.js >= 20 konnte nicht installiert werden."
  fi
fi
echo "    node: $(node -v 2>/dev/null || echo unbekannt)  npm: $(npm -v 2>/dev/null || echo unbekannt)"
echo "    java: $(java -version 2>&1 | head -n1 || echo unbekannt)"

# ── Docker (optional, non-fatal) ────────────────────────────────────────────
install_docker() {
  if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
    systemctl enable --now docker >/dev/null 2>&1 || true
    return 0
  fi
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL --retry 3 https://download.docker.com/linux/debian/gpg \
    -o /etc/apt/keyrings/docker.asc || return 1
  chmod a+r /etc/apt/keyrings/docker.asc
  # shellcheck disable=SC1091
  . /etc/os-release
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -qq || return 1
  apt-get install -y -qq --no-install-recommends \
    docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin >/dev/null || return 1
  systemctl enable --now docker >/dev/null 2>&1 || return 1
  docker info >/dev/null 2>&1 || return 1
  return 0
}

echo ">>> Docker für optionale Module installieren (kann fehlschlagen, Kern-App läuft trotzdem) ..."
if install_docker; then
  DOCKER_OK=1
  echo "    Docker bereit: $(docker --version 2>/dev/null || true)"
else
  echo "    WARNUNG: Docker konnte nicht installiert/gestartet werden – Module sind deaktiviert." >&2
fi

echo ">>> Systemuser + Verzeichnisse ..."
if ! id -u juravalley &>/dev/null; then
  useradd --system --home-dir "$INSTALL_DIR" --no-create-home --shell /usr/sbin/nologin juravalley
fi
if getent group docker >/dev/null 2>&1; then
  usermod -aG docker juravalley >/dev/null 2>&1 || true
fi
mkdir -p "$INSTALL_DIR" "$DATA_DIR" "$DATA_DIR/modules" "$DATA_DIR/einvoice" "$DATA_DIR/laws" "$DATA_DIR/tmp" "$ENV_DIR" "$KOSIT_DIR/xrechnung"

echo ">>> JuraValley-Quellcode laden ..."
if [[ "$LOCAL_TARBALL" == "1" && -f /tmp/juravalley.tar.gz ]]; then
  echo "    nutze lokal gepushtes Tarball"
else
  curl -fsSL --retry 3 --retry-delay 2 "${TARBALL_URL}" -o /tmp/juravalley.tar.gz
fi
rm -rf /tmp/juravalley-src && mkdir -p /tmp/juravalley-src
tar -xzf /tmp/juravalley.tar.gz -C /tmp/juravalley-src --strip-components=1
for f in app/main.py app/config.py app/requirements.txt web/package.json deploy/juravalley.service; do
  [[ -f "/tmp/juravalley-src/$f" ]] || die "Unerwartete Repo-Struktur: $f fehlt im Tarball."
done

echo ">>> Quellcode nach ${INSTALL_DIR} kopieren (Daten, .env, venvs bleiben erhalten) ..."
rm -rf "$INSTALL_DIR/app" "$INSTALL_DIR/web" "$INSTALL_DIR/deploy"
mkdir -p "$INSTALL_DIR/app" "$INSTALL_DIR/web" "$INSTALL_DIR/deploy"
cp -a /tmp/juravalley-src/app/. "$INSTALL_DIR/app/"
cp -a /tmp/juravalley-src/web/. "$INSTALL_DIR/web/"
cp -a /tmp/juravalley-src/deploy/. "$INSTALL_DIR/deploy/"
[[ -f /tmp/juravalley-src/README.md ]] && cp -a /tmp/juravalley-src/README.md "$INSTALL_DIR/README.md"
[[ -f /tmp/juravalley-src/LICENSE ]] && cp -a /tmp/juravalley-src/LICENSE "$INSTALL_DIR/LICENSE"

echo ">>> Backend-venv + Python-Abhängigkeiten ..."
if [[ ! -x "$INSTALL_DIR/.venv/bin/python" ]]; then
  python3 -m venv "$INSTALL_DIR/.venv"
fi
"$INSTALL_DIR/.venv/bin/pip" install --quiet --upgrade pip wheel
"$INSTALL_DIR/.venv/bin/pip" install --quiet -r "$INSTALL_DIR/app/requirements.txt"

echo ">>> Frontend bauen (npm ci + vite build) ..."
cd "$INSTALL_DIR/web"
if [[ -f package-lock.json ]]; then
  if ! npm ci --no-audit --no-fund --loglevel=error; then
    echo "    npm ci fehlgeschlagen – versuche npm install ..."
    npm install --no-audit --no-fund --loglevel=error
  fi
else
  npm install --no-audit --no-fund --loglevel=error
fi
npm run build
[[ -f "$INSTALL_DIR/web/dist/index.html" ]] || die "Frontend-Build fehlgeschlagen: web/dist/index.html fehlt."
rm -rf "$INSTALL_DIR/web/node_modules"
echo "    Frontend gebaut."

# ── KoSIT-Validator + XRechnung-Konfiguration ───────────────────────────────
install_kosit() {
  local api_validator api_config jar_url cfg_url tag ver tmpdir
  tmpdir=$(mktemp -d /tmp/kosit.XXXXXX)
  api_validator=$(curl -fsSL --max-time 15 https://api.github.com/repos/itplr-kosit/validator/releases/latest 2>/dev/null || true)
  tag=$(printf '%s' "$api_validator" | jq -r '.tag_name // empty' 2>/dev/null || true)
  [[ -n "$tag" ]] || tag="v1.6.3"
  ver="${tag#v}"
  jar_url=$(printf '%s' "$api_validator" | jq -r '.assets[]?.browser_download_url // empty' 2>/dev/null | head -n1 || true)
  [[ -n "$jar_url" ]] || jar_url="https://github.com/itplr-kosit/validator/releases/download/${tag}/validator-${ver}-standalone.jar"
  api_config=$(curl -fsSL --max-time 15 https://api.github.com/repos/itplr-kosit/validator-configuration-xrechnung/releases/latest 2>/dev/null || true)
  cfg_url=$(printf '%s' "$api_config" | jq -r '.assets[]?.browser_download_url // empty' 2>/dev/null | head -n1 || true)
  [[ -n "$cfg_url" ]] || cfg_url="https://github.com/itplr-kosit/validator-configuration-xrechnung/releases/download/v2026-08-31/xrechnung-3.0.2-validator-configuration-2026-08-31.zip"
  if ! curl -fsSL --retry 3 --max-time 120 "$jar_url" -o "$tmpdir/validator.jar"; then
    rm -rf "$tmpdir"; return 1
  fi
  if ! curl -fsSL --retry 3 --max-time 120 "$cfg_url" -o "$tmpdir/config.zip"; then
    rm -rf "$tmpdir"; return 1
  fi
  rm -f "$KOSIT_DIR"/validator-*.jar
  install -m 0644 "$tmpdir/validator.jar" "$KOSIT_DIR/validator-${ver}-standalone.jar"
  rm -rf "$KOSIT_DIR/xrechnung" && mkdir -p "$KOSIT_DIR/xrechnung"
  unzip -q -o "$tmpdir/config.zip" -d "$KOSIT_DIR/xrechnung"
  [[ -f "$KOSIT_DIR/xrechnung/scenarios.xml" ]] || { rm -rf "$tmpdir"; return 1; }
  KOSIT_VERSION="${ver}"
  rm -rf "$tmpdir"
  return 0
}

echo ">>> KoSIT-Validator (XRechnung) installieren ..."
if install_kosit; then
  if java -jar "$KOSIT_DIR"/validator-*-standalone.jar --help >/dev/null 2>&1; then
    echo "    KoSIT-Validator ${KOSIT_VERSION} bereit."
  else
    echo "    WARNUNG: Validator-JAR startet nicht mit Java – E-Rechnung deaktiviert." >&2
    KOSIT_VERSION="unbekannt"
  fi
else
  echo "    WARNUNG: KoSIT-Validator konnte nicht geladen werden – E-Rechnung deaktiviert." >&2
fi

# ── GETTSIM (separates venv, optional/non-fatal) ────────────────────────────
echo ">>> GETTSIM-Steuermodell installieren (separates venv, kann einige Minuten dauern) ..."
if [[ -x "$GETTSIM_VENV/bin/python" ]] && "$GETTSIM_VENV/bin/python" -c 'import gettsim' >/dev/null 2>&1; then
  GETTSIM_VERSION=$("$GETTSIM_VENV/bin/python" -c 'import gettsim; print(getattr(gettsim, "__version__", "?"))' 2>/dev/null || echo "?")
  echo "    GETTSIM bereits vorhanden: ${GETTSIM_VERSION}"
else
  rm -rf "$GETTSIM_VENV"
  if python3 - <<'PYCHK'
import sys
raise SystemExit(0 if (3, 12) <= sys.version_info[:2] <= (3, 14) else 1)
PYCHK
  then
    if python3 -m venv "$GETTSIM_VENV" \
       && "$GETTSIM_VENV/bin/pip" install --quiet --upgrade pip wheel \
       && "$GETTSIM_VENV/bin/pip" install --quiet gettsim pandas; then
      GETTSIM_VERSION=$("$GETTSIM_VENV/bin/python" -c 'import gettsim; print(getattr(gettsim, "__version__", "?"))' 2>/dev/null || echo "?")
      echo "    GETTSIM ${GETTSIM_VERSION} installiert."
    else
      echo "    WARNUNG: GETTSIM konnte nicht installiert werden – Steuerrechner deaktiviert." >&2
      rm -rf "$GETTSIM_VENV"
    fi
  else
    echo "    WARNUNG: Python $(python3 -c 'import sys; print("%d.%d"%sys.version_info[:2])') passt nicht zu GETTSIM (braucht 3.12–3.14)." >&2
    rm -rf "$GETTSIM_VENV"
  fi
fi

echo ">>> Laufzeit-Konfiguration (${ENV_FILE}) ..."
if [[ ! -f "$ENV_FILE" ]]; then
  {
    echo "# JuraValley – Laufzeit-Konfiguration (chmod 600, nie ins Repo)"
    echo "JURAVALLEY_PUBLIC_HOST=${PUBLIC_HOST}"
    [[ -n "$OLLAMA_URL" ]] && echo "OLLAMA_URL=${OLLAMA_URL}"
    [[ -n "$OPENROUTER_API_KEY" ]] && echo "OPENROUTER_API_KEY=${OPENROUTER_API_KEY}"
    [[ -n "$OLDP_API_TOKEN" ]] && echo "OLDP_API_TOKEN=${OLDP_API_TOKEN}"
    [[ -n "$GITHUB_TOKEN" ]] && echo "GITHUB_TOKEN=${GITHUB_TOKEN}"
  } > "$ENV_FILE"
  ENV_CREATED=1
  echo "    ${ENV_FILE} neu angelegt."
else
  if grep -q '^JURAVALLEY_PUBLIC_HOST=' "$ENV_FILE"; then
    sed -i "s|^JURAVALLEY_PUBLIC_HOST=.*|JURAVALLEY_PUBLIC_HOST=${PUBLIC_HOST}|" "$ENV_FILE"
  else
    echo "JURAVALLEY_PUBLIC_HOST=${PUBLIC_HOST}" >> "$ENV_FILE"
  fi
  echo "    ${ENV_FILE} bleibt erhalten (Secrets werden nicht überschrieben)."
fi
chmod 0600 "$ENV_FILE"
chown root:root "$ENV_FILE"

echo ">>> systemd-Unit installieren ..."
install -m 0644 "$INSTALL_DIR/deploy/juravalley.service" /etc/systemd/system/juravalley.service
if getent group docker >/dev/null 2>&1; then
  sed -i '/^\[Service\]/a SupplementaryGroups=docker' /etc/systemd/system/juravalley.service
fi

{
  echo "APP_VERSION=$(grep -E '^APP_VERSION' "$INSTALL_DIR/app/config.py" | head -n1 | cut -d'"' -f2)"
  echo "PYTHON_VERSION=${PY_VER}"
  echo "NODE_VERSION=$(node -v 2>/dev/null || echo unbekannt)"
  echo "KOSIT_VERSION=${KOSIT_VERSION}"
  echo "GETTSIM_VERSION=${GETTSIM_VERSION}"
  echo "DOCKER_OK=${DOCKER_OK}"
  echo "ENV_CREATED=${ENV_CREATED}"
  echo "INSTALLED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "$INSTALL_DIR/.versions"

# Rechte: Code root-owned, Daten dem Dienstuser
chown -R root:root "$INSTALL_DIR/app" "$INSTALL_DIR/web" "$INSTALL_DIR/deploy" "$KOSIT_DIR" 2>/dev/null || true
chown -R juravalley:juravalley "$DATA_DIR"
chmod 0750 "$DATA_DIR"
chmod 0750 "$DATA_DIR/modules" "$DATA_DIR/einvoice" "$DATA_DIR/laws" "$DATA_DIR/tmp"

echo ">>> Dienst aktivieren + starten ..."
systemctl daemon-reload
systemctl enable juravalley >/dev/null 2>&1 || true
systemctl restart juravalley || true

echo ">>> Healthcheck im Container (Port ${PORT}) ..."
HEALTH_OK=""
for _ in $(seq 1 60); do
  if curl -fs -o /dev/null --max-time 2 "http://127.0.0.1:${PORT}/health"; then
    HEALTH_OK=1
    break
  fi
  sleep 1
done
if [[ -z "$HEALTH_OK" ]]; then
  echo "--- journalctl -u juravalley ---" >&2
  journalctl -u juravalley -n 80 --no-pager >&2 || true
  die "JuraValley antwortet nach Start nicht auf Port ${PORT}."
fi
if ! systemctl is-active --quiet juravalley; then
  echo "--- juravalley Zustand ---" >&2
  systemctl status juravalley --no-pager -l >&2 || true
  journalctl -u juravalley -n 60 --no-pager >&2 || true
  die "Dienst juravalley läuft nicht."
fi
echo ">>> Healthcheck OK (HTTP 200 auf /health, Dienst aktiv)."

rm -rf /tmp/juravalley-src /tmp/juravalley.tar.gz /tmp/nodesource-setup.sh
echo ">>> Setup abgeschlossen."
INNEREOF
}

run_inner_setup() {
  CURRENT_STAGE="App-Installation"
  local ct_id="$1" mode="$2" local_flag=0
  header "⚙️  Installiere JuraValley im Container ${ct_id}"
  write_inner_script
  pct push "$ct_id" "$TMP_DIR/setup-inner.sh" /root/setup-inner.sh
  if [[ -n "$TARBALL_SRC" && -f "$TARBALL_SRC" ]]; then
    msg_info "Pushe lokales Tarball ${TARBALL_SRC} in den Container"
    pct push "$ct_id" "$TARBALL_SRC" /tmp/juravalley.tar.gz
    local_flag=1
  fi
  pct exec "$ct_id" -- env \
      PORT="$APP_PORT" TARBALL_URL="$TARBALL_URL" SETUP_MODE="$mode" \
      LOCAL_TARBALL="$local_flag" PUBLIC_HOST="$CT_IP" \
      OPENROUTER_API_KEY="$OPENROUTER_API_KEY" OLLAMA_URL="$OLLAMA_URL" \
      OLDP_API_TOKEN="$OLDP_API_TOKEN" GITHUB_TOKEN="$GITHUB_TOKEN" \
      bash -c 'set -o pipefail; bash /root/setup-inner.sh 2>&1 | tee /var/log/juravalley-setup.log'
}

# ── Verifikation ────────────────────────────────────────────────────────────
verify_installation() {
  CURRENT_STAGE="Verifikation"
  local ct_id="$1" tries=0
  header "✅ Verifikation"

  while ! pct exec "$ct_id" -- systemctl is-active --quiet "$SERVICE_NAME" 2>/dev/null; do
    tries=$((tries + 1))
    if ((tries >= 30)); then
      pct exec "$ct_id" -- systemctl status "$SERVICE_NAME" --no-pager -l 2>/dev/null | head -n 20 || true
      pct exec "$ct_id" -- journalctl -u "$SERVICE_NAME" -n 40 --no-pager 2>/dev/null || true
      msg_err "Service ${SERVICE_NAME} läuft nicht."
      exit 1
    fi
    sleep 1
  done
  msg_ok "Service ${SERVICE_NAME} ist aktiv"

  if curl -fsS --max-time 10 "http://${CT_IP}:${APP_PORT}${HEALTH_PATH}" | grep -q '"status":"ok"'; then
    msg_ok "Health-Check antwortet unter http://${CT_IP}:${APP_PORT}${HEALTH_PATH}"
  else
    msg_err "Health-Check antwortet nicht auf Port ${APP_PORT}"
    pct exec "$ct_id" -- journalctl -u "$SERVICE_NAME" -n 60 --no-pager 2>/dev/null || true
    exit 1
  fi
  if curl -fsS --max-time 10 "http://${CT_IP}:${APP_PORT}/" | grep -q '<div id="root">'; then
    msg_ok "Frontend wird ausgeliefert"
  else
    msg_warn "Frontend-HTML nicht erkannt – bitte im Browser prüfen."
  fi
  if curl -fsS --max-time 10 "http://${CT_IP}:${APP_PORT}/api/modules" | grep -q '"modules"'; then
    msg_ok "API /api/modules antwortet"
  else
    msg_warn "API /api/modules antwortet nicht wie erwartet."
  fi
}

# ── Zusammenfassung ─────────────────────────────────────────────────────────
summary() {
  local ct_id="$1" mode="${2:-install}" mode_word="installiert"
  [[ "$mode" == "update" ]] && mode_word="aktualisiert"
  local versions kosit gettsim docker_ok
  versions=$(pct exec "$ct_id" -- sh -c 'cat /opt/juravalley/.versions 2>/dev/null' || true)
  kosit=$(printf '%s\n' "$versions" | awk -F= '/^KOSIT_VERSION=/{print $2}')
  gettsim=$(printf '%s\n' "$versions" | awk -F= '/^GETTSIM_VERSION=/{print $2}')
  docker_ok=$(printf '%s\n' "$versions" | awk -F= '/^DOCKER_OK=/{print $2}')
  printf '\n'
  msg_ok "${APP_NAME} wurde erfolgreich ${mode_word}."
  printf '  URL       : %shttp://%s:%s%s\n' "$GN" "$CT_IP" "$APP_PORT" "$CL"
  printf '  Hostname  : %s\n' "$APP_SLUG"
  printf '  CTID      : %s\n' "$ct_id"
  local storage_info
  storage_info=$(pct config "$ct_id" 2>/dev/null | awk -F': ' '/^rootfs/ {split($2, a, ":"); print a[1]; exit}' || true)
  printf '  Ressourcen: %s vCPU, %s MB RAM, %s GB Disk' "$CPU" "$RAM" "$DISK"
  [[ -n "$storage_info" ]] && printf ' (%s)' "$storage_info"
  printf '\n'
  printf '  E-Rechnung: KoSIT %s\n' "${kosit:-unbekannt}"
  printf '  Steuer    : GETTSIM %s\n' "${gettsim:-0}"
  printf '  Docker    : %s\n' "$([[ "$docker_ok" == "1" ]] && echo "verfügbar (optionale Module)" || echo "nicht verfügbar – Kern-App läuft)")"
  printf '  OpenRouter: %s\n' "$([[ -n "$OPENROUTER_API_KEY" ]] && echo "Key gesetzt" || echo "kein Key (in Einstellungen setzbar)")"
  printf '  Ollama    : %s\n' "$([[ -n "$OLLAMA_URL" ]] && echo "$OLLAMA_URL" || echo "nicht gesetzt (in Einstellungen setzbar)")"
  printf '  Daten     : /var/lib/juravalley (SQLite, Reports, Module) – vor Updates sichern\n'
  printf '  Update    : install/juravalley.sh --update (bzw. One-Liner mit -- --update)\n'
  printf '  Status    : install/juravalley.sh --status (bzw. One-Liner mit -- --status)\n' 
  printf '  Konsole   : pct enter %s\n' "$ct_id"
}

# ── Update ──────────────────────────────────────────────────────────────────
update_script() {
  CURRENT_STAGE="Update"
  local found=""
  if [[ -n "${CTID:-}" ]]; then
    found="$CTID"
  else
    found=$(find_ct_id || true)
  fi
  if [[ -z "$found" ]]; then
    msg_err "Keine JuraValley-Installation gefunden. CTID setzen: CTID=… bash $0 --update"
    exit 1
  fi
  CTID="$found"
  pct status "$CTID" &>/dev/null || { msg_err "Container ${CTID} existiert nicht."; exit 1; }
  if ! ct_is_ours "$CTID"; then
    msg_err "Container ${CTID} ist kein JuraValley-Container (Hostname passt nicht). Abbruch."
    exit 1
  fi
  pct status "$CTID" | grep -q running || pct start "$CTID"
  wait_for_container
  local saved_or="$OPENROUTER_API_KEY" saved_oll="$OLLAMA_URL" saved_oldp="$OLDP_API_TOKEN" saved_gh="$GITHUB_TOKEN"
  OPENROUTER_API_KEY=""; OLLAMA_URL=""; OLDP_API_TOKEN=""; GITHUB_TOKEN=""
  run_inner_setup "$CTID" update
  OPENROUTER_API_KEY="$saved_or"; OLLAMA_URL="$saved_oll"; OLDP_API_TOKEN="$saved_oldp"; GITHUB_TOKEN="$saved_gh"
  verify_installation "$CTID"
  summary "$CTID" update
  cleanup_tmp
  msg_ok "Update abgeschlossen."
}

# ── Status ──────────────────────────────────────────────────────────────────
status_script() {
  CURRENT_STAGE="Status"
  local found=""
  if [[ -n "${CTID:-}" ]]; then
    found="$CTID"
  else
    found=$(find_ct_id || true)
  fi
  [[ -n "$found" ]] || { msg_err "Keine JuraValley-Installation gefunden."; exit 1; }
  CTID="$found"
  local state ip onboot
  state=$(pct status "$CTID" 2>/dev/null | awk '{print $2}')
  onboot=$(pct config "$CTID" 2>/dev/null | awk -F': ' '/^onboot/ {print $2}')
  printf 'CTID     : %s (%s, onboot=%s)\n' "$CTID" "$state" "${onboot:-?}"
  if [[ "$state" == "running" ]]; then
    ip=$(pct exec "$CTID" -- ip -4 -o addr show dev eth0 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -n1 || true)
    printf 'IP       : %s\n' "$ip"
    printf 'Service  : %s\n' "$(pct exec "$CTID" -- systemctl is-active "$SERVICE_NAME" 2>/dev/null || true)"
    if [[ -n "$ip" ]]; then
      printf 'Health   : %s\n' "$(curl -fsS --max-time 5 "http://${ip}:${APP_PORT}${HEALTH_PATH}" 2>/dev/null || echo 'nicht erreichbar')"
    fi
    pct exec "$CTID" -- sh -c 'cat /opt/juravalley/.versions 2>/dev/null' || true
  else
    printf 'IP       : – (Container gestoppt: pct start %s)\n' "$CTID"
  fi
}

# ── Hauptablauf ─────────────────────────────────────────────────────────────
main() {
  require_root
  TMP_DIR=$(mktemp -d /tmp/juravalley-install.XXXXXX)

  case "$ACTION" in
    status)  status_script;  exit 0 ;;
    update)  update_script;  exit 0 ;;
  esac

  if [[ -z "$CTID" ]]; then
    CTID=$(next_free_id)
  fi

  # Idempotenz: existierender Container → Update anbieten (nur wenn es unsere App ist).
  if pct status "$CTID" &>/dev/null; then
    if ! ct_is_ours "$CTID"; then
      msg_err "ID ${CTID} ist bereits von einem anderen Container belegt. Bitte eine freie CTID wählen."
      exit 1
    fi
    msg_warn "Container ${CTID} existiert bereits (JuraValley)."
    if ((NON_INTERACTIVE)) || ask_yes_no "Update von ${APP_NAME} in ${CTID} durchführen?" y; then
      update_script
      exit 0
    fi
    msg_info "Kein Update gewünscht – beende."
    exit 0
  fi

  if ((!NON_INTERACTIVE)); then
    local input
    ask "Container-ID" "$CTID" input
    while ! validate_ctid "$input"; do
      ask "Container-ID" "$CTID" input
    done
    CTID="$input"
    ask "CPU-Kerne" "$CPU" CPU
    ask "RAM in MB" "$RAM" RAM
  fi

  # Storage zuerst wählen (Thin-Pool bevorzugt, sonst Storage mit genug Platz).
  select_storage

  # Passt die Disk-Größe nicht in den Storage? Interaktiv Default automatisch anpassen.
  local avail_kb avail_gb=""
  avail_kb=$(storage_avail_kb "$STORAGE")
  if [[ "$avail_kb" =~ ^[0-9]+$ ]] && (( avail_kb > 0 )); then
    avail_gb=$(( avail_kb / 1024 / 1024 ))
    if (( DISK * 1024 * 1024 > avail_kb )) && (( !NON_INTERACTIVE )); then
      local fit_gb=$(( avail_gb - 2 ))
      if (( fit_gb < 15 )); then
        msg_err "In ${STORAGE} sind nur ~${avail_gb} GB frei – zu wenig für JuraValley (mindestens 15 GB nötig)."
        msg_err "Bitte Platz freiräumen oder STORAGE/DISK explizit setzen."
        exit 1
      fi
      msg_warn "In ${STORAGE} sind nur ~${avail_gb} GB frei (angefordert: ${DISK} GB)."
      msg_info "Disk-Größe wird auf ${fit_gb} GB angepasst (2 GB Reserve für den Host)."
      DISK=$fit_gb
    fi
  fi

  if ((!NON_INTERACTIVE)); then
    local input
    while true; do
      ask "Disk in GB" "$DISK" input
      if ! [[ "$input" =~ ^[0-9]+$ ]] || (( input < 15 )); then
        msg_warn "Bitte eine ganze Zahl ≥ 15 eingeben."
        continue
      fi
      if [[ -n "$avail_gb" ]] && (( input > avail_gb )); then
        msg_warn "In ${STORAGE} sind nur ~${avail_gb} GB frei. Bitte maximal ${avail_gb} GB wählen."
        continue
      fi
      DISK=$input
      break
    done
    if ask_yes_no "Unprivileged Container (empfohlen)?" y; then
      UNPRIV=1
    else
      UNPRIV=0
      msg_warn "Privileged Container: mehr Rechte im Host-Kernel. Nur wenn die App es zwingend braucht."
    fi
    ask "Statische IP (CIDR, leer = DHCP)" "$STATIC_IP" STATIC_IP
    if [[ -n "$STATIC_IP" ]]; then
      ask "Gateway" "$GATEWAY" GATEWAY
    fi
    ask "Root-Passwort für den Container (leer = generieren)" "$CT_PASSWORD" CT_PASSWORD
    [[ -n "$CT_PASSWORD" ]] || CT_PASSWORD=$(openssl rand -base64 12)
    ask "Ollama-URL im LAN (optional, z. B. http://10.120.1.50:11434)" "$OLLAMA_URL" OLLAMA_URL
    if [[ -z "$OPENROUTER_API_KEY" ]]; then
      ask_secret "OpenRouter API-Key (optional, Eingabe verborgen)" OPENROUTER_API_KEY
    fi
  fi

  check_storage_space
  select_template
  # ID kann sich während der Rückfragen geändert haben (parallele Installationen):
  # interaktiv automatisch die nächste freie ID nehmen, nicht-interaktiv abbrechen.
  while ! validate_ctid "$CTID"; do
    if (( NON_INTERACTIVE )); then
      exit 1
    fi
    CTID=$(next_free_id)
    msg_warn "Gewählte ID inzwischen belegt – nutze nächste freie ID ${CTID}."
  done
  create_container
  wait_for_container
  run_inner_setup "$CTID" install
  verify_installation "$CTID"
  summary "$CTID" install
  cleanup_tmp
}

main "$@"
