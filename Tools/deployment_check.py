"""Deployment readiness for a generated scene.

A scene that names a placeholder relay is a test scene, and a scene that names
no relay at all is unconfigured. Neither may be deployed. This check reads the
serialized `castHosts` and says which one it is.

It is deliberately separate from the release test: the shipped test scene is
*supposed* to name a placeholder, so the release test must not fail on it. This
check is run when someone intends to deploy.

    python3 Tools/deployment_check.py <scene.unity>

Exit 0 ready, 1 not ready, 2 the scene could not be read.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

PLACEHOLDERS = ("example", ".invalid", ".test", "localhost")


def cast_hosts(text: str) -> list:
    """The serialized castHosts list. Unity writes it as a YAML sequence."""
    match = re.search(r"^\s*castHosts:\s*\[(.*?)\]\s*$", text, re.M)
    if match:
        inner = match.group(1).strip()
        return [] if not inner else [p.strip() for p in inner.split(",") if p.strip()]
    match = re.search(r"^\s*castHosts:\s*$\n((?:\s*-\s*.*\n)+)", text, re.M)
    if not match:
        return []
    return [line.split("-", 1)[1].strip() for line in match.group(1).splitlines()
            if line.strip().startswith("-")]


def deployment_field(text: str) -> bool:
    # Unity serializes a bool as 1 or 0, not true or false.
    match = re.search(r"^\s*deployment:\s*(\w+)", text, re.M)
    return bool(match) and match.group(1).lower() in ("1", "true")


def main(argv) -> int:
    if len(argv) != 1 or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 2
    path = Path(argv[0])
    if not path.is_file():
        print("no such scene: %s" % path)
        return 2
    text = path.read_text(errors="replace")
    hosts = cast_hosts(text)
    if not hosts:
        print("NOT READY  unconfigured: the scene names no relay host")
        return 1
    placeholders = [h for h in hosts if any(p in h.lower() for p in PLACEHOLDERS)]
    if placeholders:
        print("NOT READY  example-only: %d of %d hosts are placeholders (%s)"
              % (len(placeholders), len(hosts), ", ".join(placeholders)))
        return 1
    if not deployment_field(text):
        print("NOT READY  the scene is not marked as a deployment")
        return 1
    print("READY  %d relay host(s): %s" % (len(hosts), ", ".join(hosts)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))