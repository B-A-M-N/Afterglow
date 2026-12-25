"""Run one Unity probe in a fresh process and gate its whole log.

Each import, generation and reopen gets its own log file, named with the
process id and a timestamp, so one run can never be read as another. The log
is gated after the process exits, never while it runs, and a forced exit of
zero does not override an error found in it.

    python3 Tools/unity_probe.py --project PATH --method AfterglowReopenProbe.Run
    python3 Tools/unity_probe.py --log /tmp/probe24.log --marker ... --completion ...
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import unity_gate  # noqa: E402

UNITY = "/home/bamn/Unity/Hub/Editor/2022.3.22f1/Editor/Unity"

MARKERS = {
    "AfterglowPrepareProbe.Run": ("[AfterglowPrepare] PASS","Three programs are paired"),
    "AfterglowReopenProbe.Run": ("[AfterglowReopen] RESULT       PASS",
                                 "[AfterglowReopen] programs=3"),
    "AfterglowGenerateProbe.Run": ("[AfterglowGenerate] RESULT       PASS",
                                   "[AfterglowGenerate] programs=3"),
}


def unique_log(directory: Path, method: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = "%s-%s-%d.log" % (method.split(".")[0], stamp, __import__("os").getpid())
    return directory / name


def run(project: Path, method: str, log: Path, timeout: int):
    # Touch the probe sources first. Unity caches the compile input list per
    # assembly, and a probe source that was removed leaves a stale entry that
    # produces CS2001 ("source file could not be found") on the next run. A
    # re-glob drops it. This is the trap the earlier probe runs hit.
    for source in sorted((project / "Assets" / "AfterglowImportProbe").rglob("*.cs")):
        source.touch()
    command = [UNITY, "-batchmode", "-nographics", "-projectPath", str(project),
               "-executeMethod", method, "-logFile", str(log), "-quit"]
    completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    return completed.returncode, log.read_text(errors="replace") if log.is_file() else ""


def main(argv) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project")
    parser.add_argument("--method", choices=sorted(MARKERS))
    parser.add_argument("--log")
    parser.add_argument("--logs", default="/tmp")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--marker")
    parser.add_argument("--completion")
    args = parser.parse_args(argv)

    if args.log:
        path = Path(args.log)
        if not path.is_file():
            print("no such log: %s" % path)
            return 2
        marker = args.marker or (MARKERS[args.method][0] if args.method else "")
        completion = args.completion or (MARKERS[args.method][1] if args.method else "")
        if not marker or not completion:
            print("a log needs --marker and --completion, or --method")
            return 2
        text = path.read_text(errors="replace")
        code = 0
    else:
        if not args.project or not args.method:
            parser.error("--project and --method are required when --log is not given")
        path = unique_log(Path(args.logs), args.method)
        code, text = run(Path(args.project), args.method, path, args.timeout)
        marker, completion = MARKERS[args.method]
        print("log          " + str(path))
        print("exit         %d" % code)

    findings, environment = unity_gate.gate(text, marker, completion)
    for kind, detail in environment:
        print("note  environment:%-14s %s" % (kind, detail))
    if code != 0:
        findings.append(("exit", "process exited %d" % code))
    for kind, detail in findings:
        print("FAIL  %-20s %s" % (kind, detail))
    print("findings=%d" % len(findings))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))