# Afterglow Host — Installer & Platform Qualification Guide

## Windows Per-User Installer (`Afterglow-Setup-x64.exe`)

Built on a Windows 10/11 x64 runner with **Inno Setup 6** (`ISCC.exe`):

1. Extract a verified `Afterglow-Kit.zip` into `build/kit-stage/Afterglow/`.
2. *(Optional for zero-prerequisite offline install)* Place a reviewed CPython 3.11 x64 runtime in `build/kit-stage/Afterglow/python-runtime/` and a vetted FFmpeg build (with `libx264`, `aac`, `vp8`, `opus` + license notices) in `build/kit-stage/Afterglow/bin/ffmpeg.exe`.
3. Compile the installer:
   ```powershell
   ISCC.exe Install\Afterglow-Setup.iss
   ```
4. Sign `dist\windows-installer\Afterglow-Setup-x64.exe` with Authenticode and record its SHA-256 alongside `Afterglow-Kit.zip`.

Upgrades and uninstall preserve `~/Videos/Afterglow`, user `companion.json`, and Windows Credential Manager entries.

## Linux Launcher & Install/Repair/Uninstall

`Start-Afterglow-Linux.sh` supports:
- `./Start-Afterglow-Linux.sh --preflight` — runs `C.companion preflight` and prints explicit package-manager commands if FFmpeg or `python3-venv` is missing (never runs `sudo` silently).
- `./Start-Afterglow-Linux.sh --install` — provisions `.venv`, Chromium, and installs the `~/.local/share/applications/afterglow-host.desktop` menu entry.
- `./Start-Afterglow-Linux.sh --repair` — rebuilds `.venv`, reinstalls dependencies/Chromium, and re-runs preflight.
- `./Start-Afterglow-Linux.sh --uninstall` — removes the desktop entry and `.venv` while preserving `~/Videos/Afterglow` and `companion.json`.

## Explicit Platform Support Matrix

| Platform | Verification Status | Remaining Gate |
| --- | --- | --- |
| **Linux x64 (Pop!_OS / Ubuntu)** | **Verified** (all 23 automated checks, Playwright Chromium, MediaMTX loopback, Unity qualification, C++ core tests) | — |
| **Windows 10/11 x64** | **Code-ready, NOT clean-VM qualified yet** (`C/lifecycle.py` Win32 `SetConsoleCtrlHandler`, `C/preflight.py` bundled `bin\ffmpeg.exe`, `Install/Afterglow-Setup.iss`, `Start-Afterglow-Windows.cmd` Python 3.10+ gate) | Requires clean Windows 10/11 x64 VM run: Inno Setup compile + Authenticode sign, named-pipe ACL/token auth, Credential Manager, FFmpeg/browser pipe cleanup, logoff/shutdown teardown, and 2-client PCVR test. |
| **macOS** | **Developer launcher only** (`Start-Afterglow-Mac.command`) | Signed & notarized `.app` bundle requires a macOS build host with Apple Developer ID. |
