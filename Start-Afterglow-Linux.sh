#!/usr/bin/env bash
# One-click launcher and installer for Afterglow Host on Linux and macOS.
# Modes:
#   --install    provision .venv, Chromium, and desktop app menu entry
#   --repair     rebuild .venv, reinstall dependencies/Chromium, run preflight
#   --uninstall  remove desktop entry and .venv (preserves Videos/Afterglow & config)
#   --preflight  verify Python, FFmpeg codecs, Chromium, and keyring without sudo
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"
APPDIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
DESKTOP="$APPDIR/afterglow-host.desktop"

if [ "${1:-}" = "--uninstall" ]; then
    rm -f "$DESKTOP"
    rm -rf "$HERE/.venv"
    echo "Removed Afterglow desktop entry and .venv. Your media library (~/Videos/Afterglow) and configuration were preserved."
    exit 0
fi

if [ "${1:-}" = "--repair" ]; then
    echo "Repairing Afterglow environment…"
    rm -rf "$HERE/.venv"
fi

PY=""
for cand in python3 python; do
    if command -v "$cand" >/dev/null 2>&1; then
        if "$cand" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
            PY="$cand"
            break
        fi
    fi
done

if [ -z "$PY" ]; then
    echo "Afterglow needs Python 3.10 or newer."
    echo "On Debian/Ubuntu, run: sudo apt install python3 python3-venv ffmpeg"
    exit 1
fi

if ! command -v ffmpeg >/dev/null 2>&1 && [ ! -x "$HERE/bin/ffmpeg" ]; then
    echo "Note: ffmpeg was not found on PATH."
    echo "On Debian/Ubuntu, install it explicitly with: sudo apt install ffmpeg"
fi

if [ -n "${AFTERGLOW_PYTHON:-}" ] && [ -x "${AFTERGLOW_PYTHON}" ] && "$AFTERGLOW_PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    VPY="$AFTERGLOW_PYTHON"
else
    if [ ! -x "$HERE/.venv/bin/python" ]; then
        echo "First run: creating Afterglow's private Python environment…"
        if ! "$PY" -m venv "$HERE/.venv"; then
            echo "Could not create a virtual environment. On Debian/Ubuntu run: sudo apt install python3-venv"
            exit 1
        fi
    fi
    VPY="$HERE/.venv/bin/python"
fi

if [ -d "$HERE/extensions" ]; then
    for ext_dir in "$HERE"/extensions/*/; do
        if [ -f "$ext_dir/manifest.json" ]; then
            ext_dir="${ext_dir%/}"
            if [ -z "${AFTERGLOW_EXTENSIONS:-}" ]; then
                export AFTERGLOW_EXTENSIONS="$ext_dir"
            else
                export AFTERGLOW_EXTENSIONS="$AFTERGLOW_EXTENSIONS:$ext_dir"
            fi
        fi
    done
fi
if ! "$VPY" -c 'import av, numpy, keyring, playwright' >/dev/null 2>&1; then
    echo "First run: installing Afterglow dependencies (this takes a few minutes)…"
    "$VPY" -m pip install --disable-pip-version-check -r requirements.txt
fi

if ! "$VPY" -c 'import sys; from pathlib import Path; from playwright.sync_api import sync_playwright; p=sync_playwright().start(); ok=Path(p.chromium.executable_path).is_file(); p.stop(); sys.exit(0 if ok else 1)' >/dev/null 2>&1; then
    echo "First run: downloading the private Chromium browser…"
    "$VPY" -m playwright install chromium
fi

if [ "${1:-}" = "--preflight" ] || [ "${1:-}" = "--repair" ]; then
    "$VPY" -m C.companion preflight
    exit $?
fi

if [ "$(uname -s)" = "Linux" ]; then
    if mkdir -p "$APPDIR" 2>/dev/null; then
        {
            printf '[Desktop Entry]\n'
            printf 'Type=Application\n'
            printf 'Name=Afterglow Host\n'
            printf 'Comment=Share a video or web player to your VRChat room\n'
            printf 'Exec=bash "%s/Start-Afterglow-Linux.sh"\n' "$HERE"
            if [ -f "$HERE/C/ui/afterglow-icon.svg" ]; then
                printf 'Icon=%s/C/ui/afterglow-icon.svg\n' "$HERE"
            fi
            printf 'WorkingDirectory=%s\n' "$HERE"
            printf 'Terminal=false\n'
            printf 'Categories=AudioVideo;Player;Network;\n'
        } > "$DESKTOP" 2>/dev/null || true
        chmod 0755 "$DESKTOP" 2>/dev/null || true
    fi
fi
if [ "${1:-}" = "--install" ]; then
    if [ "$(uname -s)" = "Linux" ]; then
        echo "Installed desktop entry at $DESKTOP"
    else
        echo "Provisioned Afterglow environment."
    fi
    "$VPY" -m C.companion preflight
    exit $?
fi

exec "$VPY" -m C.companion window "$@"
