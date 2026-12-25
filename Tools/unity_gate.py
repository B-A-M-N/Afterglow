"""Gate a Unity probe log.

A PASS marker is not evidence. The whole log is read after the process exits,
and any of these is a failure:

  * a C# compiler error
  * an UdonSharp error, including "not exposed to Udon"
  * a prefab or scene upgrade deferred because of script errors
  * Unity reporting that scripts have compiler errors
  * an unhandled exception, a fatal error or a crash
  * a missing completion record
  * a missing PASS marker

One editor-internal exception is classified separately, because it is
reproduced in isolation and is not this project's code: Unity's
SceneTemplateService calls SceneTemplateUtils.GetSceneTemplateInfos() on every
scene save, and that method throws ArgumentNullException in this project even
with no scene template assets present. It is reported as an environment
finding, never silently, and only when the caller has explicitly allowed it.

Exit 0 pass, 1 findings, 2 the log could not be read or gated.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

FATAL = (
    ("csharp-error", re.compile(r"(?m)^.*\berror CS\d+\b")),
    ("udonsharp-error", re.compile(
        r"UdonSharp[^\n]*(?:\berror\b|is not exposed to Udon)", re.I)),
    ("deferred-upgrade", re.compile(
        r"(?:prefab|scene) upgrade deferred until script errors are resolved", re.I)),
    ("compile-failed", re.compile(r"Scripts have compiler errors", re.I)),
    ("fatal", re.compile(r"(?:Fatal Error|Caught fatal signal|Obtained \d+ stack frames)", re.I)),
    ("unhandled-exception", re.compile(r"(?m)^\s*(?:System\.)?[A-Za-z0-9_.]*Exception\b")),
)

# Reported, never hidden. Allowed only with --allow-environment.
ENVIRONMENT = (
    ("unity-scene-template", re.compile(
        r"ArgumentNullException: Value cannot be null\.\s*\nParameter name: type\s*\n"
        r"\s*at System\.Activator\.CreateInstance")),
)


def _line_at(text: str, index: int) -> str:
    start = text.rfind("\n", 0, index) + 1
    end = text.find("\n", index)
    return text[start:end if end >= 0 else len(text)].strip()[:200]


def _mask(text: str, spans) -> str:
    """Blank out spans so a classified finding is not counted twice."""
    chars = list(text)
    for start, end in spans:
        for i in range(start, end):
            if chars[i] != "\n":
                chars[i] = " "
    return "".join(chars)


def gate(text: str, marker: str, completion: str):
    """Return (findings, environment). Findings empty means pass.

    Environment findings are real and reported, but they are not this
    project's defects: they are classified only after being reproduced in
    isolation, and the caller decides whether to accept them.
    """
    findings = []
    environment = []
    spans = []
    for kind, pattern in ENVIRONMENT:
        for match in pattern.finditer(text):
            spans.append((match.start(), match.end()))
            environment.append((kind, _line_at(text, match.start())))
    scan = _mask(text, spans) if spans else text
    for kind, pattern in FATAL:
        match = pattern.search(scan)
        if match:
            findings.append((kind, _line_at(text, match.start())))
    if completion not in text:
        findings.append(("missing-completion", "no %r record" % completion))
    if marker not in text:
        findings.append(("missing-marker", "no %r marker" % marker))
    return findings, environment


def main(argv) -> int:
    if len(argv) < 3 or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 2
    allow = "--allow-environment" in argv
    positional = [a for a in argv if not a.startswith("--")]
    path = Path(positional[0])
    marker, completion = positional[1], positional[2]
    if not path.is_file():
        print("no such log: %s" % path)
        return 2
    findings, environment = gate(path.read_text(errors="replace"), marker, completion)
    for kind, detail in environment:
        print("note  environment:%-14s %s" % (kind, detail))
    for kind, detail in findings:
        print("FAIL  %-20s %s" % (kind, detail))
    if environment and not allow:
        print("the environment finding above is not accepted; pass --allow-environment")
        return 1
    print("findings=%d" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))