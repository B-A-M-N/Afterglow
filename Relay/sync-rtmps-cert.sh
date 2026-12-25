#!/usr/bin/env bash
# Sync Caddy's Let's Encrypt certificate for AFTERGLOW_DOMAIN into MediaMTX's cert
# directory and restart afterglow-mediamtx only when the certificate or key changes.
set -euo pipefail

DOMAIN="${1:-${AFTERGLOW_DOMAIN:-}}"
if [ -z "$DOMAIN" ]; then
    echo "sync-rtmps-cert: set AFTERGLOW_DOMAIN or pass the relay domain as \$1" >&2
    exit 2
fi

CADDY_DATA="${CADDY_DATA_DIR:-/var/lib/caddy/.local/share/caddy}"
SRC_DIR="${CADDY_CERT_DIR:-$CADDY_DATA/certificates/acme-v02.api.letsencrypt.org-directory/$DOMAIN}"
DEST_DIR="${AFTERGLOW_CERT_DIR:-/opt/afterglow-relay/certs}"
OWNER="${AFTERGLOW_USER:-afterglow}"

SRC_CRT="$SRC_DIR/$DOMAIN.crt"
SRC_KEY="$SRC_DIR/$DOMAIN.key"

if [ ! -r "$SRC_CRT" ] || [ ! -r "$SRC_KEY" ]; then
    echo "sync-rtmps-cert: certificate not found in $SRC_DIR" >&2
    exit 1
fi

install -d -m 0700 -o "$OWNER" -g "$OWNER" "$DEST_DIR"

changed=0
if ! cmp -s "$SRC_CRT" "$DEST_DIR/fullchain.pem" 2>/dev/null; then
    install -m 0600 -o "$OWNER" -g "$OWNER" "$SRC_CRT" "$DEST_DIR/fullchain.pem"
    changed=1
fi
if ! cmp -s "$SRC_KEY" "$DEST_DIR/privkey.pem" 2>/dev/null; then
    install -m 0600 -o "$OWNER" -g "$OWNER" "$SRC_KEY" "$DEST_DIR/privkey.pem"
    changed=1
fi

if [ "$changed" -eq 1 ]; then
    echo "sync-rtmps-cert: updated TLS cert/key for $DOMAIN"
    if systemctl is-active --quiet afterglow-mediamtx.service 2>/dev/null; then
        systemctl restart afterglow-mediamtx.service
    fi
fi
