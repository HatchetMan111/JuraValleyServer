#!/usr/bin/env bash
# =============================================================================
#  🧪 JuraValley – Mock-Harness
#  Testet install/juravalley.sh End-to-End gegen gemockte Proxmox-Umgebung:
#    - unshare -rm mappt den Harness-User auf root (EUID-Prüfung des Scripts)
#    - pct/pveam/pvesm/pvesh/qm/curl/uname/sleep als Mocks
#    - Host-Logik (CT-Anlage, Storage, Update, Status, Fehlerpfade) läuft echt
#    - der vom Installer erzeugte In-Container-Setup-Script wird abgefangen und
#      syntaktisch/statisch geprüft (das echte Setup läuft im PVE-Test)
#  Usage: bash harness/run.sh            (Exit 0 = alle Cases grün)
#         HARNESS_VERBOSE=1 bash harness/run.sh
#         HARNESS_KEEP=1 bash harness/run.sh
# =============================================================================
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SCRIPT="$ROOT/install/juravalley.sh"
[[ -f "$SCRIPT" ]] || { echo "✘ Installer nicht gefunden: $SCRIPT"; exit 1; }

MK=$(mktemp -d /tmp/juravalley-harness.XXXXXX)
KEEP="${HARNESS_KEEP:-0}"
trap 'if [[ "$KEEP" == "1" ]]; then echo "(Behalten: $MK)"; else rm -rf "$MK"; fi' EXIT
HS="$MK/state"
HOSTBIN="$MK/bin-host"
CASES="$MK/cases"
mkdir -p "$HS" "$HOSTBIN" "$CASES" "$MK/etc" "$MK/var/log" "$MK/root" "$MK/tmp" \
         "$MK/opt" "$MK/usr/local/bin"

CT_IP="10.120.5.42"
PASSED=0
FAILED=0
CUR_NAME=""
CUR_DIR=""

pass() { PASSED=$((PASSED + 1)); echo "  ✔ $CUR_NAME – $1"; }
fail() { FAILED=$((FAILED + 1)); echo "  ✘ $CUR_NAME – $1"; [[ -n "${2:-}" ]] && echo "      ↳ $2"; }
t() { CUR_NAME="$1"; CUR_DIR=$(mktemp -d "$CASES/case.XXXXXX"); }

assert_exit() { local want="$1" got="$2"; if [[ "$got" == "$want" ]]; then pass "exit=$got (erwartet $want)"; else fail "exit=$got, erwartet $want"; fi; }
assert_out() { if /bin/grep -qF -- "$1" "$CUR_DIR/out.log" 2>/dev/null; then pass "Ausgabe enthält: $1"; else fail "Ausgabe enthält NICHT: $1"; fi; }
assert_no_out() { if /bin/grep -qF -- "$1" "$CUR_DIR/out.log" 2>/dev/null; then fail "Ausgabe enthält (sollte nicht): $1"; else pass "Ausgabe enthält nicht: $1"; fi; }
assert_oregex() { if /bin/grep -qE -- "$1" "$CUR_DIR/out.log" 2>/dev/null; then pass "Ausgabe matcht: $1"; else fail "Ausgabe matcht NICHT: $1"; fi; }
assert_file() { if [[ -f "$1" ]]; then pass "Datei: ${1#"$MK"}"; else fail "Datei fehlt: ${1#"$MK"}"; fi; }
assert_no_file() { if [[ -e "$1" ]]; then fail "Datei existiert (sollte nicht): ${1#"$MK"}"; else pass "Datei existiert nicht: ${1#"$MK"}"; fi; }
assert_fcontains() { if [[ -f "$1" ]] && /bin/grep -qF -- "$2" "$1"; then pass "$(basename "$1") enthält: $2"; else fail "$(basename "$1") enthält NICHT: $2"; fi; }
assert_no_fcontains() { if [[ -f "$1" ]] && /bin/grep -qF -- "$2" "$1"; then fail "$(basename "$1") enthält (sollte nicht): $2"; else pass "$(basename "$1") enthält nicht: $2"; fi; }
assert_calls() {
    local want="$1" needle="$2" got
    got=$(/bin/grep -cF -- "$needle" "$HS/calls.log" 2>/dev/null || true)
    if (( got >= want )); then pass "Calls ≥$want: $needle (ist $got)"; else fail "Calls <$want: $needle (ist $got)"; fi
}
assert_no_calls() {
    local needle="$1" got
    got=$(/bin/grep -cF -- "$needle" "$HS/calls.log" 2>/dev/null || true)
    if (( got == 0 )); then pass "Keine Calls: $needle"; else fail "Calls vorhanden (sollte 0): $needle (ist $got)"; fi
}
dump_fail() {
    if [[ "${HARNESS_VERBOSE:-0}" == "1" && -s "$CUR_DIR/out.log" ]]; then
        echo "      ── out.log ──" >&2
        sed 's/^/      | /' "$CUR_DIR/out.log" | tail -n 40 >&2
    fi
}

realbin() { env -i /bin/sh -c "command -v $1"; }
link_real() {
    local dest="$1"; shift
    local b
    for b in "$@"; do
        local p
        p=$(realbin "$b" || true)
        [[ -n "$p" ]] && ln -sf "$p" "$dest/$b"
    done
}
REAL_LIST=(bash sh env awk sed grep cut head tail tr od mktemp tee openssl seq cat mv cp rm
    mkdir chmod dirname basename sort uniq readlink date printf ls touch stat id hostname
    sha256sum install wc ln base64 tar gzip)
link_real "$HOSTBIN" "${REAL_LIST[@]}"
for m in pct pveam pvesm pvesh qm curl uname sleep; do
    ln -sf "$MK/mock-$m" "$HOSTBIN/$m"
done

# ══════════════════════════ Mock-Binaries ══════════════════════════════════
cat > "$MK/mock-sleep" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF

cat > "$MK/mock-uname" <<'EOF'
#!/usr/bin/env bash
if [[ "${1:-}" == "-m" ]]; then echo "x86_64"; else echo "Linux"; fi
exit 0
EOF

cat > "$MK/mock-qm" <<'EOF'
#!/usr/bin/env bash
echo "qm $*" >> "${HARNESS_STATE:?}/calls.log"
exit 2
EOF

cat > "$MK/mock-pvesh" <<'EOF'
#!/usr/bin/env bash
set -u
HS="${HARNESS_STATE:?}"
echo "pvesh $*" >> "$HS/calls.log"
if [[ "$*" == *"nextid"* ]]; then
    echo "\"$(/bin/cat "$HS/nextid" 2>/dev/null || echo 128)\""
    exit 0
fi
exit 0
EOF

cat > "$MK/mock-pveam" <<'EOF'
#!/usr/bin/env bash
set -u
HS="${HARNESS_STATE:?}"
echo "pveam $*" >> "$HS/calls.log"
sub="${1:-}"; shift || true
case "$sub" in
    available)
        if [[ -f "$HS/no_template" ]]; then exit 0; fi
        echo "system          debian-13-standard_13.6-1_amd64.tar.zst  123456789"
        echo "system          debian-13-standard_13.6-1_arm64.tar.zst  123456789"
        echo "system          debian-12-standard_12.7-1_amd64.tar.zst  123456789"
        exit 0 ;;
    download)
        tpl="${2:-}"
        mkdir -p "$HS/templates"
        touch "$HS/templates/$(basename "$tpl")"
        exit 0 ;;
    list)
        for f in "$HS"/templates/*; do
            [[ -e "$f" ]] && echo "local:vztmpl/$(basename "$f") 100.00MB"
        done
        exit 0 ;;
    update) exit 0 ;;
esac
exit 0
EOF

cat > "$MK/mock-pvesm" <<'EOF'
#!/usr/bin/env bash
set -u
HS="${HARNESS_STATE:?}"
echo "pvesm $*" >> "$HS/calls.log"
printf 'Name Type Status Total Used Available %%\n'
if [[ -f "$HS/space_tight" ]]; then
    echo "local-lvm lvmthin active 165195776 155000000 10195776 93.83%"
    echo "local dir active 71126168 31032316 40000000 43.63%"
elif [[ -f "$HS/no_thin" ]]; then
    echo "local dir active 100000000 20000000 80000000 20.00%"
else
    echo "local-lvm lvmthin active 500000000 100000000 400000000 20.00%"
    echo "local dir active 100000000 20000000 80000000 20.00%"
fi
exit 0
EOF

cat > "$MK/mock-curl" <<'EOF'
#!/usr/bin/env bash
set -u
HS="${HARNESS_STATE:?}"
url=""
for a in "$@"; do
    case "$a" in
        http://*|https://*) url="$a" ;;
    esac
done
echo "curl ${url:-$*}" >> "$HS/calls.log"
case "$url" in
    */health)
        if [[ -f "$HS/health_down" ]]; then exit 7; fi
        echo '{"status":"ok","app":"JuraValley","version":"0.1.0"}'
        exit 0 ;;
    */api/modules) echo '{"modules":[]}' ; exit 0 ;;
    */) echo '<!doctype html><html><body><div id="root"></div></body></html>'; exit 0 ;;
esac
exit 0
EOF

cat > "$MK/mock-pct" <<'EOF'
#!/usr/bin/env bash
set -u
HS="${HARNESS_STATE:?}"
MK="$(dirname "$HS")"
echo "pct ${1:-} ${2:-}" >> "$HS/calls.log"
cmd="${1:-}"; id="${2:-}"
[[ $# -gt 0 ]] && shift
[[ $# -gt 0 ]] && shift

rewrite_path() {
    local a="$1"
    # Reihenfolge wichtig: MK beginnt mit /tmp/ – erst interne Pfade, dann /root/
    a="${a//\/var\/log\//$MK/var/log/}"
    a="${a//\/tmp\//$MK/tmp/}"
    a="${a//\/root\//$MK/root/}"
    printf '%s' "$a"
}

case "$cmd" in
    list)
        printf 'VMID       Status     Lock         Name\n'
        [[ -s "$HS/ct_list" ]] && /bin/cat "$HS/ct_list"
        exit 0 ;;
    status)
        f="$HS/ct_${id}.status"
        [[ -f "$f" ]] || exit 2
        echo "status: $(/bin/cat "$f")"; exit 0 ;;
    create)
        if [[ -f "$HS/create_fail" ]]; then echo "mock: create fehlgeschlagen" >&2; exit 255; fi
        tmpl="${1:-}"; shift || true
        tmpl_base="${tmpl##*/}"
        if [[ ! -f "$HS/templates/$tmpl_base" ]]; then echo "mock: Template $tmpl nicht vorhanden" >&2; exit 2; fi
        { echo "TEMPLATE=$tmpl"; echo "ARGS=$*"; } > "$HS/ct_${id}.create"
        hostname="ct-$id"; prev=""
        for a in "$@"; do
            if [[ "$prev" == "--hostname" ]]; then hostname="$a"; fi
            prev="$a"
        done
        echo "$id running $hostname" >> "$HS/ct_list"
        echo "running" > "$HS/ct_${id}.status"
        echo "$hostname" > "$HS/ct_${id}.hostname"
        exit 0 ;;
    start)
        [[ -f "$HS/ct_${id}.status" ]] || { echo "mock: CT $id unbekannt" >&2; exit 2; }
        echo "running" > "$HS/ct_${id}.status"
        exit 0 ;;
    stop)
        [[ -f "$HS/ct_${id}.status" ]] || { echo "mock: CT $id unbekannt" >&2; exit 2; }
        echo "stopped" > "$HS/ct_${id}.status"
        exit 0 ;;
    destroy)
        rm -f "$HS/ct_${id}".status "$HS/ct_${id}".create "$HS/ct_${id}".hostname
        /bin/sed -i "/^$id /d" "$HS/ct_list"
        exit 0 ;;
    config)
        [[ -f "$HS/ct_${id}.create" ]] || exit 2
        args=$(/bin/sed -n 's/^ARGS=//p' "$HS/ct_${id}.create")
        hn=$(/bin/cat "$HS/ct_${id}.hostname" 2>/dev/null || echo ct-$id)
        get_opt() {
            local key=$1 prev="" a
            for a in $args; do
                if [[ "$prev" == "$key" ]]; then printf '%s' "$a"; return; fi
                prev="$a"
            done
        }
        rootfs_arg=$(get_opt --rootfs)
        echo "hostname: $hn"
        echo "onboot: $(get_opt --onboot)"
        echo "rootfs: ${rootfs_arg%%:*}:vm-${id}-disk-0,size=${rootfs_arg##*:}G"
        exit 0 ;;
    set)
        exit 0 ;;
    push)
        src="${1:-}"; dst="${2:-}"
        dst2="$(rewrite_path "$dst")"
        /bin/mkdir -p "$(/usr/bin/dirname "$dst2")"
        /bin/cp "$src" "$dst2"
        exit 0 ;;
    exec)
        [[ "${1:-}" == "--" ]] && shift
        all="$*"
        if [[ "$all" == *"ip -4 -o addr"* ]]; then
            [[ -f "$HS/no_ip" ]] && exit 0
            printf '2: eth0    inet %s/24 scope global eth0\n' "$( /bin/cat "$HS/ct_ip" 2>/dev/null || echo 10.120.5.42 )"
            exit 0
        fi
        if [[ "$all" == *"systemctl is-active"* ]]; then
            if [[ -f "$HS/svc_down" ]]; then exit 3; fi
            echo "active"
            exit 0
        fi
        if [[ "$all" == *"systemctl status"* ]]; then echo "juravalley.service - mock"; exit 0; fi
        if [[ "$all" == *"journalctl"* ]]; then echo "mock journal"; exit 0; fi
        if [[ "$all" == *"cat /opt/juravalley/.versions"* ]]; then
            [[ -f "$HS/versions" ]] && { /bin/cat "$HS/versions"; exit 0; }
            exit 1
        fi
        if [[ "$all" == *"/root/setup-inner.sh"* ]]; then
            printf '%s\n' "$all" > "$HS/inner_args.log"
            if [[ -f "$HS/inner_fail" ]]; then echo "mock: setup-inner fehlgeschlagen" >&2; exit 1; fi
            /usr/bin/touch "$HS/svc_juravalley"
            /bin/cat > "$HS/versions" <<'VERS'
APP_VERSION=0.1.0
KOSIT_VERSION=1.6.3
GETTSIM_VERSION=1.4.0
DOCKER_OK=1
ENV_CREATED=1
INSTALLED_AT=2026-12-19T00:00:00Z
VERS
            exit 0
        fi
        exit 0 ;;
esac
exit 0
EOF
chmod +x "$MK"/mock-*

# ── Zustand ─────────────────────────────────────────────────────────────────
reset_state() {
    rm -rf "$HS" "$MK/etc" "$MK/root" "$MK/tmp" "$MK/opt" "$MK/var" "$MK/usr"
    mkdir -p "$HS" "$HS/templates" "$MK/etc" "$MK/root" "$MK/tmp" "$MK/opt" "$MK/var/log" "$MK/usr/local/bin"
    echo "$CT_IP" > "$HS/ct_ip"
    : > "$HS/ct_list"
    echo "128" > "$HS/nextid"
}

seed_ct() { # seed_ct <id> <hostname> [status]
    local id="$1" hn="$2" st="${3:-running}"
    echo "$id $st $hn" >> "$HS/ct_list"
    echo "$st" > "$HS/ct_${id}.status"
    echo "$hn" > "$HS/ct_${id}.hostname"
    cat > "$HS/ct_${id}.create" <<EOF
TEMPLATE=local:vztmpl/debian-13-standard_13.6-1_amd64.tar.zst
ARGS=--hostname $hn --cores 4 --memory 8192 --swap 8192 --rootfs local-lvm:40 --net0 name=eth0,bridge=vmbr0,ip=dhcp --unprivileged 1 --features nesting=1,keyctl=1 --onboot 1 --start 1
EOF
}

run_installer() {
    ( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" \
        HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
        bash "$SCRIPT" "$@" > "$CUR_DIR/out.log" 2>&1 )
    local ec=$?
    dump_fail
    echo "$ec"
}

echo "════════════════════════════════════════════════════════════"
echo " 🧪 JuraValley Harness – $(date +%H:%M:%S)"
echo "════════════════════════════════════════════════════════════"

# ── Statische Checks ────────────────────────────────────────────────────────
t "Syntax & Lint"
if bash -n "$SCRIPT" 2>"$CUR_DIR/out.log"; then pass "bash -n ok"; else fail "bash -n fehlgeschlagen"; fi
if command -v shellcheck >/dev/null 2>&1; then
    if shellcheck -S warning "$SCRIPT" >>"$CUR_DIR/out.log" 2>&1; then pass "shellcheck sauber"; else fail "shellcheck Warnungen"; fi
else
    pass "shellcheck nicht installiert (übersprungen)"
fi

# ── A. Argumente ────────────────────────────────────────────────────────────
t "--help"
reset_state
ec=$(run_installer --help); assert_exit 0 "$ec"
assert_out "JuraValley-Installer für Proxmox VE"
assert_out "--update"
assert_out "--status"
assert_out "--non-interactive"
assert_out "OPENROUTER_API_KEY"

t "Unbekannte Option"
reset_state
ec=$(run_installer --quatsch); assert_exit 1 "$ec"
assert_out "Unbekannte Option: --quatsch"

# ── B. Frische Installation (non-interactive, Defaults) ─────────────────────
t "Frische Installation (non-interactive, Defaults 4/8192/40)"
reset_state
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    CTID=128 OPENROUTER_API_KEY=sk-test-123456 OLLAMA_URL=http://10.0.0.9:11434 \
    bash "$SCRIPT" --non-interactive >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 0 "$ec"
assert_out "JuraValley wurde erfolgreich installiert."
assert_out "http://10.120.5.42:8795"
assert_out "CTID      : 128"
assert_out "E-Rechnung: KoSIT 1.6.3"
assert_out "Steuer    : GETTSIM 1.4.0"
assert_out "Docker    : verfügbar"
assert_out "OpenRouter: Key gesetzt"
assert_out "Ollama    : http://10.0.0.9:11434"
assert_out "Thin-Pool"
assert_file "$HS/ct_128.create"
assert_fcontains "$HS/ct_128.create" "hostname juravalley"
assert_fcontains "$HS/ct_128.create" "--cores 4"
assert_fcontains "$HS/ct_128.create" "--memory 8192"
assert_fcontains "$HS/ct_128.create" "--rootfs local-lvm:40"
assert_fcontains "$HS/ct_128.create" "--unprivileged 1"
assert_fcontains "$HS/ct_128.create" "--features nesting=1,keyctl=1"
assert_fcontains "$HS/ct_128.create" "--onboot 1"
assert_fcontains "$HS/ct_128.create" "debian-13-standard_13.6-1_amd64.tar.zst"
assert_file "$MK/root/setup-inner.sh"
assert_fcontains "$HS/inner_args.log" "PUBLIC_HOST=10.120.5.42"
assert_fcontains "$HS/inner_args.log" "OPENROUTER_API_KEY=sk-test-123456"
assert_fcontains "$HS/inner_args.log" "OLLAMA_URL=http://10.0.0.9:11434"
assert_calls 1 "pct create 128"
assert_calls 1 "pvesm status"
assert_calls 1 "pveam download local debian-13-standard_13.6-1_amd64.tar.zst"
assert_calls 1 "curl http://10.120.5.42:8795/health"
assert_calls 1 "curl http://10.120.5.42:8795/api/modules"

t "In-Container-Setup: Syntax & Pflichtinhalte"
INNER="$MK/root/setup-inner.sh"
if bash -n "$INNER" 2>"$CUR_DIR/out.log"; then pass "setup-inner.sh bash -n ok"; else fail "setup-inner.sh Syntaxfehler"; fi
if command -v shellcheck >/dev/null 2>&1; then
    if shellcheck -S warning -e SC2086,SC1091,SC2016 "$INNER" >>"$CUR_DIR/out.log" 2>&1; then pass "setup-inner.sh shellcheck sauber"; else fail "setup-inner.sh shellcheck Warnungen"; fi
fi
for needle in "default-jre-headless" "install_docker" "docker-compose-plugin" "gettsim pandas" \
    "itplr-kosit/validator" "xrechnung/scenarios.xml" "npm ci" "npm run build" \
    "useradd --system" "chmod 0600" "systemctl enable juravalley" "Europe/Berlin" \
    "JURAVALLEY_PUBLIC_HOST" "DOCKER_OK=1" "standalone.jar"; do
    assert_fcontains "$INNER" "$needle"
done
assert_fcontains "$INNER" "DOCKER_OK=1"
assert_no_fcontains "$INNER" "set -x"

t "Benutzerdefinierte Ressourcen"
reset_state
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    CTID=129 CPU=2 RAM=4096 DISK=16 bash "$SCRIPT" --non-interactive >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 0 "$ec"
assert_fcontains "$HS/ct_129.create" "--cores 2"
assert_fcontains "$HS/ct_129.create" "--memory 4096"
assert_fcontains "$HS/ct_129.create" "--rootfs local-lvm:16"
assert_out "2 vCPU, 4096 MB RAM, 16 GB Disk"

t "Nächste freie CTID von pvesh"
reset_state
echo "140" > "$HS/nextid"
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    bash "$SCRIPT" --non-interactive >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 0 "$ec"
assert_out "CTID      : 140"
assert_file "$HS/ct_140.create"

# ── C. Storage-Fälle ────────────────────────────────────────────────────────
t "Speicher knapp → größter Storage + Abbruch mit Hinweis"
reset_state
touch "$HS/space_tight"
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    CTID=128 DISK=40 bash "$SCRIPT" --non-interactive >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 1 "$ec"
assert_out "Kein Storage hat 40 GB frei"
assert_out "Nicht genug Platz in local"
assert_out "DISK=38"
assert_no_calls "pct create"
assert_no_file "$HS/ct_128.create"

t "Speicher knapp, aber 10 GB → Ausweichen auf local"
reset_state
touch "$HS/space_tight"
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    CTID=128 DISK=10 bash "$SCRIPT" --non-interactive >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 0 "$ec"
assert_out "Thin-Pool zu klein"
assert_fcontains "$HS/ct_128.create" "--rootfs local:10"

t "Interaktiv: Storage-Wahl + Disk-Auto-Anpassung (Default-Antworten)"
reset_state
touch "$HS/space_tight"
printf '\n\n\n\n\n\n\n\n\n' > "$HS/answers"
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    bash "$SCRIPT" < "$HS/answers" >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 0 "$ec"
assert_out "Kein Storage hat 40 GB frei"
assert_out "Disk-Größe wird auf 36 GB angepasst"
assert_out "Speicherplatz geprüft: 36 GB benötigt, ~38 GB frei in local"
assert_fcontains "$HS/ct_128.create" "--rootfs local:36"
assert_out "JuraValley wurde erfolgreich installiert."

t "Interaktiv: zu große Disk-Eingabe wird abgelehnt und neu gefragt"
reset_state
touch "$HS/space_tight"
printf '\n\n\n40\n20\nj\n\n\n\n\n' > "$HS/answers"
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    bash "$SCRIPT" < "$HS/answers" >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 0 "$ec"
assert_out "Bitte maximal 38 GB wählen"
assert_fcontains "$HS/ct_128.create" "--rootfs local:20"

t "Kein Thin-Pool → Fallback auf dir-Storage"
reset_state
touch "$HS/no_thin"
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    CTID=128 DISK=10 bash "$SCRIPT" --non-interactive >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 0 "$ec"
assert_out "Kein Thin-Pool"
assert_fcontains "$HS/ct_128.create" "--rootfs local:10"

t "Kein Template verfügbar → Abbruch"
reset_state
touch "$HS/no_template"
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    CTID=128 bash "$SCRIPT" --non-interactive >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 1 "$ec"
assert_out "Kein Template debian-13-standard"
assert_no_calls "pct create"

# ── D. Validierung & Kollisionen ────────────────────────────────────────────
t "Ungültige CTID"
reset_state
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    CTID=abc bash "$SCRIPT" --non-interactive >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 1 "$ec"
assert_out "CTID muss numerisch sein"

t "Belegte CTID (fremder Container) → Abbruch"
reset_state
seed_ct 150 "anderer-container"
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    CTID=150 bash "$SCRIPT" --non-interactive >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 1 "$ec"
assert_out "anderen Container belegt"
assert_no_calls "pct create"
assert_no_fcontains "$HS/inner_args.log" "anderer-container"

# ── E. Update & Idempotenz ──────────────────────────────────────────────────
t "Bestehender JuraValley-CT → Update statt Neuanlage"
reset_state
seed_ct 128 "juravalley"
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    CTID=128 bash "$SCRIPT" --non-interactive >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 0 "$ec"
assert_out "erfolgreich aktualisiert"
assert_no_calls "pct create 128"
assert_file "$HS/inner_args.log"
assert_fcontains "$HS/inner_args.log" "SETUP_MODE=update"
assert_fcontains "$HS/inner_args.log" "OPENROUTER_API_KEY="

t "Explizites CTID=124 bei zwei JuraValley-CTs → gezielt 124 aktualisieren"
reset_state
seed_ct 117 "juravalley" running
seed_ct 124 "juravalley" running
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    CTID=124 bash "$SCRIPT" --non-interactive --update >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 0 "$ec"
assert_out "CTID      : 124"
assert_calls 1 "pct exec 124"
assert_no_calls "pct exec 117"
assert_fcontains "$HS/inner_args.log" "SETUP_MODE=update"

t "--update ohne CTID findet Container über Hostname"
reset_state
seed_ct 133 "juravalley" stopped
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    bash "$SCRIPT" --non-interactive --update >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 0 "$ec"
assert_out "erfolgreich aktualisiert"
assert_out "CTID      : 133"
assert_calls 1 "pct start 133"
assert_fcontains "$HS/inner_args.log" "SETUP_MODE=update"

t "--update ohne Installation → Fehler"
reset_state
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    bash "$SCRIPT" --non-interactive --update >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 1 "$ec"
assert_out "Keine JuraValley-Installation gefunden"

t "--update mit fremdem CTID → Abbruch"
reset_state
seed_ct 150 "fremd"
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    CTID=150 bash "$SCRIPT" --non-interactive --update >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 1 "$ec"
assert_out "kein JuraValley-Container"

# ── F. Fehlerpfade ──────────────────────────────────────────────────────────
t "pct create schlägt fehl → Fehlerkette"
reset_state
touch "$HS/create_fail"
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    CTID=128 bash "$SCRIPT" --non-interactive >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 255 "$ec"
assert_out "==================== FEHLER"
assert_out "Phase     : Container-Erstellung"
assert_out "CTID      : 128"
assert_out "Exit-Code :"

t "In-Container-Setup schlägt fehl → Fehlerkette"
reset_state
touch "$HS/inner_fail"
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    CTID=128 bash "$SCRIPT" --non-interactive >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 1 "$ec"
assert_out "Phase     : App-Installation"
assert_out "mock: setup-inner fehlgeschlagen"

t "Healthcheck schlägt fehl → Abbruch mit Diagnose"
reset_state
touch "$HS/health_down"
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    CTID=128 bash "$SCRIPT" --non-interactive >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 1 "$ec"
assert_out "Health-Check antwortet nicht"
assert_out "Health-Check antwortet nicht auf Port 8795"

t "Service nicht aktiv → Abbruch"
reset_state
touch "$HS/svc_down"
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    CTID=128 bash "$SCRIPT" --non-interactive >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 1 "$ec"
assert_out "Service juravalley läuft nicht"

t "Keine IP nach Container-Start"
reset_state
touch "$HS/no_ip"
# Container-Start liefert keine IP → wait_for_container bricht nach 90 Schleifen ab (sleep gemockt)
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    CTID=128 bash "$SCRIPT" --non-interactive >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 1 "$ec"
assert_out "keine IPv4-Adresse"

# ── G. Status ───────────────────────────────────────────────────────────────
t "--status"
reset_state
seed_ct 128 "juravalley"
cat > "$HS/versions" <<'VERS'
APP_VERSION=0.1.0
KOSIT_VERSION=1.6.3
GETTSIM_VERSION=1.4.0
DOCKER_OK=1
ENV_CREATED=1
INSTALLED_AT=2026-12-19T00:00:00Z
VERS
ec=$( unshare -rm env -i PATH="$HOSTBIN:/usr/sbin:/usr/bin:/sbin:/bin" HARNESS_STATE="$HS" HOME="$MK/root" TERM=dumb LANG=C.UTF-8 \
    bash "$SCRIPT" --status >"$CUR_DIR/out.log" 2>&1; echo $? )
assert_exit 0 "$ec"
assert_out "CTID     : 128 (running, onboot=1)"
assert_out "IP       : 10.120.5.42"
assert_out "Service  : active"
assert_out '"status":"ok"'
assert_out "KOSIT_VERSION=1.6.3"

echo
echo "════════════════════════════════════════════════════════════"
printf " Ergebnis: %s grün, %s rot\n" "$PASSED" "$FAILED"
echo "════════════════════════════════════════════════════════════"
[[ "$FAILED" -eq 0 ]]
