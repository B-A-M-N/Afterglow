"""Extension identity helpers: deterministic IDs and operator-supplied extensions."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
from typing import List, Optional, Tuple


def _extension_dir() -> Path:
    return Path(__file__).resolve().parent / "extension"


def _extension_id_for_dir(ext_dir: Path) -> str:
    """Chromium's deterministic extension ID for an unpacked directory.

    With a manifest "key" it is the hash of the decoded public key; without one
    Chromium hashes the resolved absolute directory path. Both map hex 0-f to a-p.
    """
    manifest_path = Path(ext_dir) / "manifest.json"
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    key_b64 = data.get("key") or ""
    if key_b64:
        try:
            der = base64.b64decode(key_b64)
        except (TypeError, ValueError):
            return ""
        digest = hashlib.sha256(der).hexdigest()[:32]
    else:
        digest = hashlib.sha256(str(Path(ext_dir).resolve()).encode("utf-8")).hexdigest()[:32]
    return "".join(chr(ord("a") + int(c, 16)) for c in digest)


def _extension_id(ext_dir: Optional[Path] = None) -> str:
    return _extension_id_for_dir(ext_dir or _extension_dir())


def _extra_extensions(configured: Tuple[str, ...]) -> List[str]:
    raw: List[str] = list(configured)
    env_val = os.environ.get("AFTERGLOW_EXTENSIONS", "").strip()
    if env_val:
        raw.extend(p for p in env_val.split(os.pathsep) if p.strip())
    result: List[str] = []
    for item in raw:
        p = Path(item).expanduser().resolve()
        if p.is_dir() and (p / "manifest.json").is_file():
            s = str(p)
            if s not in result:
                result.append(s)
    return result
