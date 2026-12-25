"""Check delimiter balance. Run the compiler separately."""
from __future__ import annotations

import glob
import re
import sys

from pathlib import Path
ROOT = str(Path(__file__).resolve().parents[1]/"Overlay/src/win")


def strip(text: str) -> str:
    # Consume comments and quoted literals in one pass so a URL inside
    # a string cannot discard tokens later on the same line.
    tokens = r"""//[^\n]*|/\*.*?\*/|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'"""
    return re.sub(tokens, "", text, flags=re.S)


def main() -> int:
    if not (Path(ROOT)/"main.cpp").exists():
        return 1
    failures = 0
    for path in sorted(glob.glob(ROOT + "/*.cpp") + glob.glob(ROOT + "/*.h")):
        with open(path, encoding="utf-8") as handle:
            body = strip(handle.read())
        braces = body.count("{") - body.count("}")
        parens = body.count("(") - body.count(")")
        name = path.rsplit("/", 1)[-1]
        if braces or parens:
            print("FAIL  %-18s braces %+d parens %+d" % (name, braces, parens))
            failures += 1
        else:
            print("OK    %-18s" % name)
    print()
    if failures:
        print("STRUCTURE FAILED: %d file(s) unbalanced" % failures)
        return 1
    print("STRUCTURE OK: every file is balanced")
    return 0


if __name__ == "__main__":
    sys.exit(main())