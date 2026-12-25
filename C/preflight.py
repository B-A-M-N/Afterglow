"""Dependency and capability preflight for Afterglow Host.

Checks actual runtime capabilities rather than merely seeing a file on PATH:
Python version, required library imports, Playwright Chromium binary, OS keyring
backend, FFmpeg executable resolution (bundled or PATH), and required codecs
(H.264/libx264 encode, AAC encode, VP8 decode, Opus decode).
"""
from __future__ import annotations

import importlib
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple


REQUIRED_ENCODERS = ("libx264", "aac")
REQUIRED_DECODERS = (("vp8", "libvpx"), ("opus", "libopus"))


def _install_root() -> Path:
    return Path(__file__).resolve().parents[1]


def find_ffmpeg() -> Optional[str]:
    """Locate FFmpeg without requiring global PATH edits.

    Search order:
      1. AFTERGLOW_FFMPEG environment override (explicit file)
      2. Bundled <install_root>/bin/ffmpeg(.exe)
      3. Standard PATH lookup via shutil.which("ffmpeg")
    """
    override = os.environ.get("AFTERGLOW_FFMPEG", "").strip()
    if override and os.path.isfile(override):
        return override
    exe = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    bundled = _install_root() / "bin" / exe
    if bundled.is_file():
        return str(bundled)
    return shutil.which("ffmpeg")


def _list_ffmpeg_names(binary: str, flag: str, timeout: float = 5.0) -> Tuple[bool, set, str]:
    try:
        proc = subprocess.run(
            [binary, "-hide_banner", flag],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, set(), str(exc)
    if proc.returncode != 0:
        return False, set(), "ffmpeg %s exited %d" % (flag, proc.returncode)
    names = set()
    for line in proc.stdout.splitlines():
        m = re.match(r"^\s*[A-Z.]{6}\s+([a-z0-9_+-]+)\s+", line)
        if m:
            names.add(m.group(1).lower())
    return True, names, ""


def check_ffmpeg_codecs(binary: Optional[str] = None) -> Dict[str, object]:
    """Execute ffmpeg to verify required encoder and decoder capabilities."""
    path = binary or find_ffmpeg()
    if not path:
        return {"ok": False, "path": None, "missing": list(REQUIRED_ENCODERS) + ["vp8", "opus"], "error": "ffmpeg is missing"}
    ok_e, encoders, err_e = _list_ffmpeg_names(path, "-encoders")
    if not ok_e:
        return {"ok": False, "path": path, "missing": list(REQUIRED_ENCODERS), "error": err_e}
    ok_d, decoders, err_d = _list_ffmpeg_names(path, "-decoders")
    if not ok_d:
        return {"ok": False, "path": path, "missing": ["vp8", "opus"], "error": err_d}
    missing: List[str] = []
    for enc in REQUIRED_ENCODERS:
        if enc not in encoders:
            missing.append("encoder:" + enc)
    for group in REQUIRED_DECODERS:
        if not any(name in decoders for name in group):
            missing.append("decoder:" + group[0])
    return {
        "ok": len(missing) == 0,
        "path": path,
        "missing": missing,
        "error": "" if not missing else ("ffmpeg missing required codecs: " + ", ".join(missing)),
    }


def _fast_chromium_binary() -> Optional[Path]:
    """Scan Playwright's browser cache for a real Chromium binary without spawning Node."""
    roots: List[Path] = []
    env_path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "").strip()
    if env_path and env_path != "0":
        roots.append(Path(env_path).expanduser())
    if sys.platform == "win32":
        roots.append(Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "ms-playwright")
        patterns = ("chromium-*/chrome-win/chrome.exe", "chromium-*/chrome-win64/chrome.exe")
    elif sys.platform == "darwin":
        roots.append(Path.home() / "Library/Caches/ms-playwright")
        patterns = ("chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium",)
    else:
        roots.append(Path.home() / ".cache/ms-playwright")
        patterns = ("chromium-*/chrome-linux/chrome", "chromium-*/chrome-linux64/chrome")
    for root in roots:
        if not root.is_dir():
            continue
        for pat in patterns:
            for match in sorted(root.glob(pat), reverse=True):
                if match.is_file():
                    return match
    return None


def _check_chromium() -> Dict[str, object]:
    fast = _fast_chromium_binary()
    if fast is not None:
        return {"ok": True, "detail": "Chromium ready"}
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            exe = Path(pw.chromium.executable_path)
            if exe.is_file():
                return {"ok": True, "detail": "Chromium ready"}
            return {"ok": False, "detail": "Playwright Chromium not installed"}
    except Exception as exc:
        return {"ok": False, "detail": "Chromium check failed (" + type(exc).__name__ + ")"}


def _check_keyring() -> Dict[str, object]:
    try:
        import keyring
        backend = keyring.get_keyring()
        name = type(backend).__name__
        if "Fail" in name or "Null" in name:
            return {"ok": False, "detail": "No usable OS keyring backend (" + name + ")"}
        return {"ok": True, "detail": name}
    except Exception as exc:
        return {"ok": False, "detail": "Keyring unavailable (" + type(exc).__name__ + ")"}


def run_preflight(check_chromium: bool = False) -> Dict[str, object]:
    """Run all local system capability checks and return a structured report."""
    py_ok = sys.version_info >= (3, 10)
    imports = {}
    mods = ["av", "numpy", "keyring", "playwright"]
    if sys.platform == "win32":
        mods.append("win32pipe")
    for mod in mods:
        try:
            importlib.import_module(mod)
            imports[mod] = True
        except Exception:
            imports[mod] = False
    ff = check_ffmpeg_codecs()
    kr = _check_keyring()
    ch = _check_chromium() if check_chromium else {"ok": imports.get("playwright", False), "detail": "Playwright import ok" if imports.get("playwright") else "Playwright missing"}
    checks = {
        "platform": {"ok": True, "detail": f"{sys.platform} ({platform.machine()})"},
        "python": {"ok": py_ok, "detail": platform.python_version()},
        "dependencies": {"ok": all(imports.values()), "detail": "all installed" if all(imports.values()) else "missing: " + ", ".join(k for k, v in imports.items() if not v)},
        "ffmpeg": {"ok": bool(ff["ok"]), "detail": "H.264/AAC/VP8/Opus verified" if ff["ok"] else str(ff["error"])},
        "chromium": ch,
        "keyring": kr,
    }
    return {
        "ok": all(item["ok"] for item in checks.values()),
        "checks": checks,
    }
