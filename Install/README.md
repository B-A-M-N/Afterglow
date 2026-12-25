# Afterglow Host — Installer & Platform Qualification Guide

## Windows Per-User Installer (`Afterglow-Setup-x64.exe`)

Built on a Windows 10/11 x64 runner with **Inno Setup 6** (`ISCC.exe`) and **VS 2022 Build Tools (`VCTools`)**:

1. Extract a verified `Afterglow-Kit.zip` into `build/kit-stage/Afterglow/`.
2. *(Optional for zero-prerequisite offline install)* Place a reviewed CPython 3.11+ x64 runtime in `build/kit-stage/Afterglow/python-runtime/` and a vetted FFmpeg build (with `libx264`, `aac`, `vp8`, `opus` + license notices) in `build/kit-stage/Afterglow/bin/ffmpeg.exe`.
3. *(Optional SteamVR Overlay component)* Configure & build `Overlay/` with OpenVR + CEF 150 (`cmake -S Overlay -B Overlay/build-win -G "Visual Studio 17 2022" -A x64 -DOPENVR_SDK_DIR=C:/OpenVR -DCEF_ROOT=C:/cef && cmake --build Overlay/build-win --config Release`) and copy `Overlay\build-win\Release\*` into `build/overlay-stage/`. When present, `Afterglow-Setup.iss` enables the **SteamVR Private Overlay** component and creates its Start Menu shortcut (`Afterglow SteamVR Overlay`).
4. Compile the installer (uses branded `C\ui\afterglow.ico` and `Install\afterglow-wizard*.bmp`):
   ```powershell
   ISCC.exe Install\Afterglow-Setup.iss
   ```
5. Record the SHA-256 of `dist\windows-installer\Afterglow-Setup-x64.exe` alongside `Afterglow-Kit.zip` (and Authenticode-sign before public distribution).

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
