#!/usr/bin/env bash
# Double-clickable macOS Finder launcher for Afterglow Host.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
chmod +x "$HERE/Start-Afterglow-Linux.sh" 2>/dev/null || true
exec bash "$HERE/Start-Afterglow-Linux.sh" "$@"
