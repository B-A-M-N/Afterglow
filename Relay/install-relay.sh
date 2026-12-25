#!/usr/bin/env bash
# Generic, idempotent installer for the Afterglow self-hosted relay on Linux (amd64 / arm64).
#
# Usage:
#   sudo bash Relay/install-relay.sh --domain relay.example.invalid --email ops@relay.example.invalid
#
# Optional flags:
#   --caddy-mode append|standalone   How to update /etc/caddy/Caddyfile (default: append)
#   --caddy-data PATH                Caddy data directory (default: /var/lib/caddy/.local/share/caddy)
#   --dest PATH                      Install directory (default: /opt/afterglow-relay)
#   --user NAME                      System service user (default: afterglow)
#   --mediamtx PATH                  Use an already-downloaded mediamtx binary instead of fetching
#   --render-only DIR                Render Caddyfile and systemd units into DIR without root changes
set -euo pipefail

STAGE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOMAIN="${AFTERGLOW_DOMAIN:-}"
EMAIL="${AFTERGLOW_EMAIL:-}"
CADDY_MODE="append"
CADDY_DATA="/var/lib/caddy/.local/share/caddy"
DEST="/opt/afterglow-relay"
SVC_USER="afterglow"
MEDIAMTX_LOCAL=""
RENDER_ONLY=""

while [ $# -gt 0 ]; do
    case "$1" in
        --domain) DOMAIN="$2"; shift 2 ;;
        --email) EMAIL="$2"; shift 2 ;;
        --caddy-mode) CADDY_MODE="$2"; shift 2 ;;
        --caddy-data) CADDY_DATA="$2"; shift 2 ;;
        --dest) DEST="$2"; shift 2 ;;
        --user) SVC_USER="$2"; shift 2 ;;
        --mediamtx) MEDIAMTX_LOCAL="$2"; shift 2 ;;
        --render-only) RENDER_ONLY="$2"; shift 2 ;;
        -h|--help)
            sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'
            exit 0
            ;;
        *) echo "Unknown argument: $1" >&2; exit 2 ;;
    esac
done

if [ -z "$DOMAIN" ] || [ -z "$EMAIL" ]; then
    echo "Required: --domain <hostname> --email <acme-email>" >&2
    exit 2
fi

if ! printf '%s' "$DOMAIN" | grep -Eq '^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$'; then
    echo "Invalid domain name: $DOMAIN" >&2
    exit 2
fi
if [ "$CADDY_MODE" != "append" ] && [ "$CADDY_MODE" != "standalone" ]; then
    echo "--caddy-mode must be 'append' or 'standalone'" >&2
    exit 2
fi

render_template() {
    local src="$1" dst="$2"
    python3 - "$src" "$dst" "$DOMAIN" "$EMAIL" "$CADDY_DATA" "$DEST" "$SVC_USER" <<'PY'
import sys
from pathlib import Path
src, dst, domain, email, caddy_data, dest, user = sys.argv[1:]
text = Path(src).read_text(encoding="utf-8")
for k, v in (
    ("{{DOMAIN}}", domain),
    ("{{EMAIL}}", email),
    ("{{CADDY_DATA_DIR}}", caddy_data),
    ("{{DEST}}", dest),
    ("{{USER}}", user),
):
    text = text.replace(k, v)
Path(dst).write_text(text, encoding="utf-8")
PY
}

render_all() {
    local outdir="$1"
    mkdir -p "$outdir"
    render_template "$STAGE/Caddyfile.template" "$outdir/Caddyfile.rendered"
    render_template "$STAGE/afterglow-auth.service.template" "$outdir/afterglow-auth.service"
    render_template "$STAGE/afterglow-mediamtx.service.template" "$outdir/afterglow-mediamtx.service"
    render_template "$STAGE/afterglow-cert-sync.service.template" "$outdir/afterglow-cert-sync.service"
    render_template "$STAGE/afterglow-cert-sync.path.template" "$outdir/afterglow-cert-sync.path"
}

if [ -n "$RENDER_ONLY" ]; then
    render_all "$RENDER_ONLY"
    echo "Rendered relay templates for $DOMAIN into $RENDER_ONLY"
    exit 0
fi

if [ "$(id -u)" -ne 0 ]; then
    echo "Run as root: sudo bash $0 --domain $DOMAIN --email $EMAIL" >&2
    exit 1
fi

for cmd in python3 curl tar sha256sum caddy systemctl; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "Missing required command: $cmd" >&2
        exit 1
    fi
done

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
render_all "$WORK/rendered"

echo "[1/7] Creating service user '$SVC_USER' and $DEST..."
if ! id -u "$SVC_USER" >/dev/null 2>&1; then
    useradd --system --home-dir "$DEST" --shell /usr/sbin/nologin --user-group "$SVC_USER"
fi
install -d -m 0750 -o "$SVC_USER" -g "$SVC_USER" "$DEST"
install -d -m 0700 -o "$SVC_USER" -g "$SVC_USER" "$DEST/certs"

echo "[2/7] Installing MediaMTX v1.23.0 binary..."
if [ -n "$MEDIAMTX_LOCAL" ]; then
    install -m 0755 -o root -g root "$MEDIAMTX_LOCAL" "$DEST/mediamtx"
elif [ ! -x "$DEST/mediamtx" ]; then
    ARCH="$(uname -m)"
    VER="v1.23.0"
    case "$ARCH" in
        x86_64|amd64)
            TAR="mediamtx_${VER}_linux_amd64.tar.gz"
            SHA="cd82c51ba450f2a495a54e3a2780c63cfe06fc2686ef453171b71759f1c30bbc"
            ;;
        aarch64|arm64)
            TAR="mediamtx_${VER}_linux_arm64.tar.gz"
            SHA="012019f4a4b63f3b6a0fded157ec849b0731e16a650e074ce0111f6769dbb8ef"
            ;;
        *)
            echo "Unsupported architecture: $ARCH (pass --mediamtx /path/to/mediamtx)" >&2
            exit 1
            ;;
    esac
    PROTO="https"
    REL_HOST="github.com"
    curl -fSL -o "$WORK/$TAR" "${PROTO}://${REL_HOST}/bluenviron/mediamtx/releases/download/${VER}/${TAR}"
    echo "$SHA  $WORK/$TAR" | sha256sum -c -
    tar -xzf "$WORK/$TAR" -C "$WORK" mediamtx
    install -m 0755 -o root -g root "$WORK/mediamtx" "$DEST/mediamtx"
fi
"$DEST/mediamtx" --version

echo "[3/7] Installing relay_auth.py, mediamtx-prod.yml, and sync-rtmps-cert.sh..."
install -m 0755 -o root -g root "$STAGE/relay_auth.py" "$DEST/relay_auth.py"
install -m 0755 -o root -g root "$STAGE/sync-rtmps-cert.sh" "$DEST/sync-rtmps-cert.sh"
python3 - "$STAGE/mediamtx-prod.yml" "$WORK/mediamtx-prod.yml" "$DEST" <<'PY'
import sys
from pathlib import Path
src, dst, dest = sys.argv[1:]
text = Path(src).read_text(encoding="utf-8").replace("/opt/afterglow-relay", dest)
Path(dst).write_text(text, encoding="utf-8")
PY
install -m 0644 -o root -g "$SVC_USER" "$WORK/mediamtx-prod.yml" "$DEST/mediamtx-prod.yml"

echo "[4/7] Ensuring $DEST/relay.env (preserving existing secrets)..."
if [ ! -f "$DEST/relay.env" ]; then
    PUB_SEC="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
    REV_SEC="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
    umask 077
    cat > "$DEST/relay.env" <<EOF
AFTERGLOW_PUBLISH_USER=host
AFTERGLOW_PUBLISH_SECRET=$PUB_SEC
AFTERGLOW_REVOKE_TOKEN=$REV_SEC
AFTERGLOW_AUTH_ADDR=127.0.0.1:19998
AFTERGLOW_REVOKE_ADDR=127.0.0.1:19999
AFTERGLOW_MTX_API_ADDR=127.0.0.1:19997
AFTERGLOW_STATE_DB=$DEST/state.sqlite3
AFTERGLOW_MAX_TTL=21600
AFTERGLOW_REAP_INTERVAL=15
EOF
    chown "$SVC_USER:$SVC_USER" "$DEST/relay.env"
    chmod 0600 "$DEST/relay.env"
    echo "Generated new $DEST/relay.env with independent 256-bit secrets."
else
    echo "Keeping existing $DEST/relay.env."
fi

echo "[5/7] Updating /etc/caddy/Caddyfile ($CADDY_MODE)..."
CADDY="/etc/caddy/Caddyfile"
TS="$(date +%Y%m%d%H%M%S)"
if [ "$CADDY_MODE" = "standalone" ] || [ ! -f "$CADDY" ]; then
    [ -f "$CADDY" ] && cp -a "$CADDY" "$CADDY.pre-afterglow-$TS.bak"
    cp "$WORK/rendered/Caddyfile.rendered" "$WORK/Caddyfile.next"
else
    if grep -q "BEGIN afterglow-relay" "$CADDY"; then
        cp "$CADDY" "$WORK/Caddyfile.next"
        echo "Caddyfile already contains afterglow-relay block; validating existing config."
    else
        cp -a "$CADDY" "$CADDY.pre-afterglow-$TS.bak"
        cat "$CADDY" > "$WORK/Caddyfile.next"
        printf "\n" >> "$WORK/Caddyfile.next"
        cat "$WORK/rendered/Caddyfile.rendered" >> "$WORK/Caddyfile.next"
    fi
fi
caddy validate --config "$WORK/Caddyfile.next" --adapter caddyfile
install -m 0644 -o root -g root "$WORK/Caddyfile.next" "$CADDY"
systemctl reload caddy || systemctl restart caddy

echo "[6/7] Installing systemd units & starting afterglow-auth..."
for unit in afterglow-auth.service afterglow-mediamtx.service afterglow-cert-sync.service afterglow-cert-sync.path; do
    install -m 0644 -o root -g root "$WORK/rendered/$unit" "/etc/systemd/system/$unit"
done
systemctl daemon-reload
systemctl enable --now afterglow-auth.service
systemctl enable --now afterglow-cert-sync.path

echo "[7/7] Waiting for Caddy TLS cert for $DOMAIN, syncing certs & starting MediaMTX..."
CERT_PATH="$CADDY_DATA/certificates/acme-v02.api.letsencrypt.org-directory/$DOMAIN/$DOMAIN.crt"
for _ in $(seq 1 30); do
    [ -r "$CERT_PATH" ] && break
    curl -sS --max-time 3 --resolve "$DOMAIN:443:127.0.0.1" "https""://$DOMAIN/hls/probe/index.m3u8" >/dev/null 2>&1 || true
    sleep 2
done

if [ -r "$CERT_PATH" ]; then
    AFTERGLOW_DOMAIN="$DOMAIN" CADDY_DATA_DIR="$CADDY_DATA" AFTERGLOW_CERT_DIR="$DEST/certs" AFTERGLOW_USER="$SVC_USER" \
        "$DEST/sync-rtmps-cert.sh"
    systemctl enable --now afterglow-mediamtx.service
else
    echo "Certificate not yet present at $CERT_PATH. Inspect: journalctl -u caddy -n 40" >&2
    exit 1
fi

echo "=== SERVICE STATUS ==="
systemctl is-active caddy afterglow-auth afterglow-mediamtx afterglow-cert-sync.path
echo "Done. Inspect generated secrets with: sudo cat $DEST/relay.env"
