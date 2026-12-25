#!/usr/bin/env python3
"""Regression test for Tools/patch-mediaui.py.

Three layers:

1. Strict validation against synthetic snippets: the search contract AND the
   runtime repairs. A source with three clean search declarations but no
   runtime repairs is rejected, as are missing, duplicate, malformed, mixed,
   unexpected and unrelated definitions.

2. Apply / idempotency / rollback / integrity against the real 0.8.0 file when
   the package is installed at Packages/gay.arti.mediaui (or MEDIAUI_PROJECT).

3. The state machine (pristine / earlier-patched / patched / unknown, migration,
   digest-checked rollback) against a synthetic fixture, so it is covered
   without shipping third-party source in the kit.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "Tools/patch-mediaui.py"
SOURCE = Path("Packages/gay.arti.mediaui/Runtime/Scripts/NyaResultsManager.cs")
PACKAGE = Path("Packages/gay.arti.mediaui/package.json")

spec = importlib.util.spec_from_file_location("patch_mediaui", TOOL)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

checks = 0


def ok(cond, label):
    global checks
    if not cond:
        raise SystemExit("FAIL " + label)
    checks += 1
    print("PASS " + label)


def defs(movies="?q=", tv="?q=", anime="?q=", extra=""):
    return (
        f'        private VRCUrl searchURL_movies = new VRCUrl("https://vrc.nya.llc/v1/mov/search{movies}");\n'
        f'        private VRCUrl searchURL_tv = new VRCUrl("https://vrc.nya.llc/v1/tv/search{tv}");\n'
        f'        private VRCUrl searchURL_anime = new VRCUrl("https://vrc.nya.llc/v1/anime/search{anime}");\n'
        + extra
    )


def patched_stub():
    return defs() + "\n".join(mod.REQUIRED) + "\n"


def run_tool(root, *args):
    return subprocess.run([sys.executable, str(TOOL), str(root), *args],
                          capture_output=True, text=True)


def main():
    # --- 1. strict validation ---------------------------------------------
    ok(mod.validate(patched_stub())[0], "complete patch accepted")

    ok(not mod.validate(defs())[0], "three clean search declarations alone rejected")
    ok("runtime repair" in mod.validate(defs())[1], "rejection names the missing runtime repairs")

    for marker in mod.REQUIRED:
        broken = patched_stub().replace(marker, "")
        ok(not mod.validate(broken)[0], f"missing repair rejected: {marker[:48]}")

    for marker in mod.FORBIDDEN:
        tainted = patched_stub() + marker + "\n"
        ok(not mod.validate(tainted)[0], f"forbidden marker rejected: {marker[:48]}")

    ok(not mod.validate(defs(tv="?q=", anime="?q=").replace(
        '        private VRCUrl searchURL_tv = new VRCUrl("https://vrc.nya.llc/v1/tv/search?q=");\n', "")
        + "\n".join(mod.REQUIRED))[0], "two of three definitions rejected")

    ok(not mod.validate("// unrelated ?q= in a comment\n")[0],
        "unrelated ?q= without definitions rejected")

    ok(not mod.validate("// ?q=\n" + defs(movies="?input=", tv="?input=", anime="?input="))[0],
        "all three ?input= with unrelated ?q= rejected")

    ok(not mod.validate(defs(extra='        private VRCUrl searchURL_extra = new VRCUrl("https://vrc.nya.llc/v1/mov/search?q=");\n')
                        + "\n".join(mod.REQUIRED))[0], "fourth searchURL definition rejected")

    ok(not mod.validate(defs(movies="?q=                        Movie Search →   ")
                        + "\n".join(mod.REQUIRED))[0], "decorative text after ?q= rejected")

    ok(not mod.validate(defs(movies="?q=", tv="?input=") + "\n".join(mod.REQUIRED))[0],
        "mixed ?q= and ?input= rejected")

    ok(not mod.validate(defs(movies="?q=") + defs(movies="?q=") + "\n".join(mod.REQUIRED))[0],
        "duplicate definitions rejected")

    ok(not mod.validate(defs(movies="?q=sting") + "\n".join(mod.REQUIRED))[0],
        "non-empty initial value rejected")

    ok(not mod.validate(defs(movies="?q=").replace("vrc.nya.llc", "evil.example")
                        + "\n".join(mod.REQUIRED))[0], "wrong host rejected")

    ok(not mod.validate(defs(movies="?q=").replace("/v1/mov/", "/v1/tv/")
                        + "\n".join(mod.REQUIRED))[0], "wrong category path rejected")

    # --- 2. real apply / rollback -----------------------------------------
    project = Path(os.environ.get("MEDIAUI_PROJECT", ROOT))
    if not (project / PACKAGE).is_file():
        print("SKIP apply/rollback: MediaUI package not installed in the kit")
    else:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            (root / PACKAGE).parent.mkdir(parents=True, exist_ok=True)
            (root / SOURCE).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(project / PACKAGE, root / PACKAGE)

            backup_src = project / SOURCE.parent / (SOURCE.name + ".afterglow-orig")
            original = (backup_src if backup_src.is_file() else project / SOURCE).read_bytes()
            (root / SOURCE).write_bytes(original)

            r = run_tool(root, "--check")
            ok(r.returncode == 1 and "FAIL" in r.stdout, "pristine file fails --check")

            r = run_tool(root)
            ok(r.returncode == 0 and "PATCHED" in r.stdout, "apply patches the pristine file")

            patched_bytes = (root / SOURCE).read_bytes()
            r = run_tool(root, "--check")
            ok(r.returncode == 0 and "complete patch verified" in r.stdout,
               "patched file passes the complete check")

            r = run_tool(root)
            ok(r.returncode == 0 and "already patched" in r.stdout, "second run is a no-op")
            ok((root / SOURCE).read_bytes() == patched_bytes, "second run leaves bytes unchanged")

            r = run_tool(root, "--rollback")
            ok(r.returncode == 0 and "ROLLED BACK" in r.stdout, "rollback restores the original")
            ok((root / SOURCE).read_bytes() == original, "rollback is byte-for-byte")

            r = run_tool(root)
            ok(r.returncode == 0 and "PATCHED" in r.stdout, "reapply after rollback works")
            ok((root / SOURCE).read_bytes() == patched_bytes, "reapply is byte-for-byte identical")

            (root / BACKUP_PATH).write_bytes(b"tampered\n")
            r = run_tool(root, "--rollback")
            ok(r.returncode == 2 and "unverified backup" in r.stdout,
               "tampered backup refuses rollback")

    # --- 3. state machine on a synthetic fixture --------------------------
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "sm"
        (root / PACKAGE).parent.mkdir(parents=True, exist_ok=True)
        (root / SOURCE).parent.mkdir(parents=True, exist_ok=True)
        (root / PACKAGE).write_text('{"name":"gay.arti.mediaui","version":"0.8.0"}')

        pristine = "HEAD\nREGION\nSTAGE1\nTAIL\n"
        earlier = "HEAD\nOLD\nSTAGE1\nTAIL\n"
        patched_text = "HEAD\nNEW\nNEW\nTAIL\n"

        old = (mod.REGIONS, mod.STAGE2, mod.PRISTINE_SHA256, mod.EARLIER_PATCHED_SHA256,
               mod.CANDIDATE_SHA256, mod.REQUIRED, mod.FORBIDDEN, mod.validate)
        try:
            mod.REGIONS = [("r", "REGION", "NEW")]
            mod.STAGE2 = [("s", "STAGE1", "NEW")]
            mod.PRISTINE_SHA256 = hashlib.sha256(pristine.encode()).hexdigest()
            mod.EARLIER_PATCHED_SHA256 = hashlib.sha256(earlier.encode()).hexdigest()
            mod.CANDIDATE_SHA256 = hashlib.sha256(b"HEAD\nCAND\nSTAGE1\nTAIL\n").hexdigest()
            mod.REQUIRED = []
            mod.FORBIDDEN = []
            mod.validate = lambda text: ("NEW" in text, "ok")

            def invoke(*args):
                argv = sys.argv
                sys.argv = ["patch-mediaui.py", str(root), *args]
                buf = io.StringIO()
                try:
                    with contextlib.redirect_stdout(buf):
                        code = mod.main()
                finally:
                    sys.argv = argv
                return code, buf.getvalue()

            (root / SOURCE).write_text(earlier)
            (root / BACKUP_PATH).write_text(pristine)
            code, out = invoke()
            ok(code == 0 and "Migrating" in out, "earlier patch migrates via the pristine backup")
            ok((root / SOURCE).read_text() == patched_text, "migration produces the patched text")

            code, out = invoke("--check")
            ok(code == 0 and "complete patch verified" in out, "migrated file validates")

            (root / SOURCE).write_text("HEAD\nHAND EDIT\nTAIL\n")
            code, out = invoke()
            ok(code == 2 and "unknown source" in out, "unknown source is refused")

            code, out = invoke("--rollback")
            ok(code == 2 and "unrecognised edits" in out, "rollback refuses unknown edits")

            (root / SOURCE).write_text("HEAD\nCAND\nSTAGE1\nTAIL\n")
            (root / BACKUP_PATH).write_text(pristine)
            code, out = invoke()
            ok(code == 0 and "Migrating from the candidate state" in out,
               "stage-1 candidate migrates via the pristine backup")
            ok((root / SOURCE).read_text() == patched_text, "candidate migration produces the patched text")
        finally:
            (mod.REGIONS, mod.STAGE2, mod.PRISTINE_SHA256, mod.EARLIER_PATCHED_SHA256,
             mod.CANDIDATE_SHA256, mod.REQUIRED, mod.FORBIDDEN, mod.validate) = old

    print(f"PASS  {checks} MediaUI patch checks")
    return 0


BACKUP_PATH = Path("Packages/gay.arti.mediaui/Runtime/Scripts/NyaResultsManager.cs.afterglow-orig")

if __name__ == "__main__":
    raise SystemExit(main())
