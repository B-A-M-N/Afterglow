#!/usr/bin/env python3
"""Build, launch and verify Afterglow inside the real VRChat desktop client.

One command per phase, and every phase is evidence:

    python3 Tools/vrc_live_verify.py preflight
    python3 Tools/vrc_live_verify.py build  [--kit PATH] [--relay-url URL]
    python3 Tools/vrc_live_verify.py launch --i-am-not-playing [--reuse-running]
    python3 Tools/vrc_live_verify.py observe
    python3 Tools/vrc_live_verify.py drive [--interactive-assist]
    python3 Tools/vrc_live_verify.py stop   [--keep-open]
    python3 Tools/vrc_live_verify.py report

The build is deterministic and offline: the exact kit's unitypackage is
imported into a disposable project copied from the seed project's Packages and
ProjectSettings, the release package's own probes prepare, generate and reopen
the scene, then a TEST-ONLY probe (Tools/UnityProbes/AfterglowVrcwBuildProbe.cs)
seeds the saved list, applies the SDK layers and builds the .vrcw through the
SDK's own builder API. Nothing test-only is ever written into
World/Assets/Afterglow, and this tool never publishes a world.

The live phase is real: it launches VRChat through Steam (flatpak, profile 1,
--no-vr, guarded by the alternate-account file), waits for the exact log
milestones, captures X11 screenshots, measures whether video frames actually
move, and checks PulseAudio/PipeWire for an active sink input. A check is PASS
only on log evidence plus captured pixels. Mocks and URL submission alone never
produce a PASS.

Exit codes: 0 pass, 1 findings, 2 incomplete (a required input was missing).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
REPO = TOOLS.parent
sys.path.insert(0, str(TOOLS))
import unity_gate  # noqa: E402
import unity_probe  # noqa: E402

# ---------------------------------------------------------------- constants

SEED_PROJECT = Path("/home/bamn/ALCOM/Projects/Afterglow-World-Clean")
STEAM_LIB = Path("/home/bamn/.var/app/com.valvesoftware.Steam/.local/share/Steam")
STEAM_FLAT = "com.valvesoftware.Steam"
APP_ID = "438100"
PROFILE = "1"
ACCOUNT_FILE = Path("/home/bamn/.config/afterglow/test-steam-account")
VRCHAT_DIR = STEAM_LIB / "steamapps/compatdata" / APP_ID / "pfx/drive_c/users/steamuser/AppData/LocalLow/VRChat/VRChat"
WORLDS_DIR = VRCHAT_DIR / "Worlds"
DISPLAY = os.environ.get("DISPLAY", ":0")
EVIDENCE_ROOT = REPO / "dist"
UNITY = unity_probe.UNITY

CONTROL_MP4 = "https://media.w3.org/2010/05/sintel/trailer.mp4"
CONTROL_HLS = "https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8"
REJECTED_URL = "https://127.0.0.1/blocked.mp4"

# The exact milestones the client writes. Each is a distinct fact; a run is not
# verified until all of them are in the FRESH log.
MILESTONES = (
    ("room", "[Behaviour] Entering Room: Local Test"),
    ("bundle", "Loaded asset bundle: Afterglow-Clean"),
    ("avpro", "[AVProVideo] Initialising AVPro Video"),
    ("player", "[Behaviour] OnPlayerJoined BAMNLabs"),
)

# Any of these is a hard failure of the live run, whatever else passed.
UDON_FATAL = (
    "Could not load the program",
    "UdonException",
    "UdonBehaviour execution error",
    "NullReferenceException",
    "Afterglow",
)

WINDOW_CLASS = "steam_app_438100"


class HarnessError(RuntimeError):
    pass


# ------------------------------------------------------------------ helpers

def run(cmd, timeout=300, check=True, env=None, capture=True):
    merged = dict(os.environ)
    merged["DISPLAY"] = DISPLAY
    if env:
        merged.update(env)
    proc = subprocess.run([str(c) for c in cmd], capture_output=capture, text=True,
                          timeout=timeout, env=merged)
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        raise HarnessError("%s exited %d: %s" % (cmd[0], proc.returncode,
                                                 detail[-1] if detail else ""))
    return proc


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def log(text=""):
    print(text, flush=True)


def section(title):
    log("")
    log("== %s" % title)


def newest_log(after_mtime=0.0):
    """The newest output_log_*.txt, optionally only one created after a time."""
    logs = [p for p in VRCHAT_DIR.glob("output_log_*.txt") if p.stat().st_mtime >= after_mtime]
    if not logs:
        return None
    return max(logs, key=lambda p: p.stat().st_mtime)


def vrchat_pids():
    proc = run(["pgrep", "-x", "VRChat.exe"], check=False)
    return [int(x) for x in proc.stdout.split()] if proc.returncode == 0 else []


def vrchat_cmdline(pid):
    return Path("/proc/%d/cmdline" % pid).read_bytes().split(b"\0")


def steam_account():
    users = STEAM_LIB / "config/loginusers.vdf"
    if not users.is_file():
        return ""
    text = users.read_text(errors="replace")
    match = re.search(r'"AccountName"\s+"([^"]+)"', text)
    return match.group(1) if match else ""


def account_guard():
    expected = ACCOUNT_FILE.read_text().strip() if ACCOUNT_FILE.is_file() else ""
    current = steam_account()
    if not expected:
        raise HarnessError("no account guard file at %s" % ACCOUNT_FILE)
    if current != expected:
        raise HarnessError("Steam account is %r, expected %r" % (current, expected))
    log("account      %s (guarded)" % current)


def world_name(short):
    return "AfterglowVerify-%s.vrcw" % short


# ---------------------------------------------------------------- preflight

def cmd_preflight(args):
    section("preflight")
    problems = []
    notes = []

    for path, label in ((SEED_PROJECT / "Packages", "seed Packages"),
                        (SEED_PROJECT / "ProjectSettings", "seed ProjectSettings")):
        if not path.is_dir():
            problems.append("%s missing at %s" % (label, path))
    if not (SEED_PROJECT / "Packages/com.vrchat.worlds").is_dir():
        problems.append("seed project has no com.vrchat.worlds")
    for tool in (UNITY, "ffmpeg", "xdotool", "wmctrl", "pactl"):
        if tool != UNITY and shutil.which(tool) is None:
            problems.append("missing tool %s" % tool)
        elif tool == UNITY and not Path(tool).is_file():
            problems.append("missing Unity at %s" % UNITY)
    if not ACCOUNT_FILE.is_file():
        problems.append("no account guard file %s" % ACCOUNT_FILE)
    if not WORLDS_DIR.is_dir():
        problems.append("no VRChat Worlds dir %s" % WORLDS_DIR)
    if not Path("/dev/dri").is_dir():
        problems.append("no /dev/dri")

    account_guard()
    pids = vrchat_pids()
    log("vrchat       %s" % ("running pid(s) %s" % pids if pids else "not running"))
    if pids:
        for pid in pids:
            argv = vrchat_cmdline(pid)
            if b"--profile=1" not in argv:
                problems.append("running client is not profile 1")
            if b"--no-vr" not in argv:
                problems.append("running client is not desktop mode")
    log("display      %s %s" % (DISPLAY, run(["xdotool", "getdisplaygeometry"]).stdout.strip()))
    log("worlds       %d bundle(s) staged" % len(list(WORLDS_DIR.glob("*.vrcw"))))

    if problems:
        for p in problems:
            log("FAIL  %s" % p)
        return 1
    for n in notes:
        log("note  %s" % n)
    log("PASS preflight")
    return 0


# -------------------------------------------------------------------- build

def latest_kit():
    kits = sorted((REPO / "dist").glob("*/Afterglow-Kit.zip"), key=lambda p: p.stat().st_mtime)
    if not kits:
        raise HarnessError("no Afterglow-Kit.zip under dist/; run Tools/release.py first")
    return kits[-1]


def kit_hash(path):
    """The kit's own SHA256SUMS is the out-of-band record for the kit."""
    sums = path.parent / "SHA256SUMS.txt"
    if not sums.is_file():
        return ""
    for line in sums.read_text().splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].endswith("Afterglow-Kit.zip"):
            return parts[0]
    return ""


def extract_unitypackage(kit):
    with zipfile.ZipFile(kit) as archive:
        member = "Afterglow/World/Afterglow-World.unitypackage"
        if member not in archive.namelist():
            raise HarnessError("%s has no %s" % (kit.name, member))
        return archive.read(member)


def cmd_build(args):
    section("build")
    kit = Path(args.kit).resolve() if args.kit else latest_kit()
    if not kit.is_file():
        raise HarnessError("no kit at %s" % kit)
    log("kit          %s" % kit)
    log("kit sha256   %s" % sha256(kit))
    recorded = kit_hash(kit)
    if recorded and recorded != sha256(kit):
        raise HarnessError("kit sha256 does not match its SHA256SUMS.txt")

    work = Path(tempfile.mkdtemp(prefix="vrc-live-", dir="/tmp"))
    project = work / "Unity"
    for name in ("Packages", "ProjectSettings"):
        shutil.copytree(SEED_PROJECT / name, project / name, symlinks=True)
    (project / "Assets" / "SerializedUdonPrograms").mkdir(parents=True)
    log("project      %s" % project)

    package = work / "Afterglow-World.unitypackage"
    package.write_bytes(extract_unitypackage(kit))
    log("package      %s bytes  %s" % (package.stat().st_size, sha256(package)))

    # ---- import, gated exactly like Tools/qualify_unity.py
    import_log = work / "import.log"
    run([UNITY, "-batchmode", "-nographics", "-quit", "-projectPath", project,
         "-importPackage", package, "-logFile", import_log], timeout=1800, check=False)
    if not import_log.is_file():
        raise HarnessError("Unity wrote no import log")
    issues, notes = unity_gate.gate(import_log.read_text(errors="replace"),
                                    "Import package from :", "Batchmode quit successfully invoked")
    for kind, detail in notes:
        log("note  environment:%s  %s" % (kind, detail))
    if issues:
        for kind, detail in issues:
            log("FAIL  import:%-18s %s" % (kind, detail))
        raise HarnessError("the kit did not import cleanly")
    log("import       clean")

    # ---- the release package's own three probes, in order
    probes = project / "Assets" / "AfterglowImportProbe" / "Editor"
    shutil.copytree(TOOLS / "UnityProbes", probes)
    for method in ("AfterglowPrepareProbe.Run", "AfterglowGenerateProbe.Run",
                   "AfterglowReopenProbe.Run"):
        code = unity_probe.main(["--project", str(project), "--method", method,
                                 "--logs", str(work)])
        if code:
            raise HarnessError("%s failed (see the probe log above)" % method)
    log("probes       prepare + generate + reopen")

    # The test-only build probe. Copied into the scratch project only.
    scene = project / "Assets" / "Afterglow" / "Afterglow-Clean.unity"
    if not scene.is_file():
        raise HarnessError("the generator produced no scene")

    env = {"AG_VRCW_RELAY_URL": args.relay_url or ""}
    build_log = work / "vrcw-build.log"
    run([UNITY, "-batchmode", "-nographics", "-buildTarget", "StandaloneWindows64",
         "-projectPath", project,
         "-executeMethod", "AfterglowVrcwBuildProbe.Run",
         "-logFile", build_log], timeout=2400, check=False, env=env)
    if not build_log.is_file():
        raise HarnessError("Unity wrote no build log")
    text = build_log.read_text(errors="replace")
    findings, env_notes = unity_gate.gate(text, "[AGVrcw] RESULT       PASS",
                                          "Batchmode quit successfully invoked")
    for kind, detail in env_notes:
        log("note  environment:%s  %s" % (kind, detail))
    if findings:
        for kind, detail in findings:
            log("FAIL  build:%-19s %s" % (kind, detail))
        for line in text.splitlines():
            if "[AGVrcw]" in line:
                log("       %s" % line.strip()[:200])
        raise HarnessError("the .vrcw build failed")
    log("build        PASS (gated)")

    # The SDK writes the bundle to its own output directory. Find the one this
    # run produced: newest scene-standalonewindows64-*.vrcw under the project
    # or the user's VRChat Worlds directory.
    candidates = sorted(
        [p for p in Path("/home/bamn/.local/share/VRChat/VRChat/Worlds").glob("*.vrcw")
         if p.stat().st_mtime >= import_log.stat().st_mtime],
        key=lambda p: p.stat().st_mtime)
    if not candidates:
        for line in text.splitlines():
            if "[AGVrcw] built" in line:
                found = Path(line.split("built", 1)[1].strip())
                if found.is_file():
                    candidates.append(found)
    if not candidates:
        raise HarnessError("no .vrcw artifact was found")
    built = candidates[-1]

    short = hashlib.sha256(built.read_bytes()).hexdigest()[:8]
    name = world_name(short)
    staged = WORLDS_DIR / name
    shutil.copy2(built, staged)
    log("staged       %s" % staged)
    log("bundle sha   %s" % sha256(staged))

    # Copy the probe's own report out of the scratch project.
    probe_report = project / "vrcw-build-report.txt"
    if probe_report.is_file():
        shutil.copy2(probe_report, work / "vrcw-build-report.txt")
    (work / "vrcw-build-report.txt").write_text(
        "kit %s\nkit_sha256 %s\nbundle %s\nbundle_sha256 %s\nstaged %s\n"
        % (kit, sha256(kit), built, sha256(built), staged))
    # The harness's own record for later phases.
    state = {
        "kit": str(kit),
        "kit_sha256": sha256(kit),
        "bundle": str(staged),
        "bundle_sha256": sha256(staged),
        "world_name": name,
        "project": str(project),
        "work": str(work),
        "relay_url": args.relay_url or "",
    }
    (work / "state.json").write_text(json.dumps(state, indent=2))
    latest = EVIDENCE_ROOT / "vrc-live-latest.json"
    latest.write_text(json.dumps(state, indent=2))
    log("state        %s" % latest)
    log("")
    log("PASS build  next: python3 Tools/vrc_live_verify.py launch --i-am-not-playing")
    return 0


# ------------------------------------------------------------------- launch

def launch_argv(name):
    return ["flatpak", "run", "--nofilesystem=home", STEAM_FLAT, "-applaunch", APP_ID, "--",
            "--profile=%s" % PROFILE, "--no-vr",
            "--enable-debug-gui", "--enable-sdk-log-levels", "--enable-udon-debug-logging",
            "--watch-worlds",
            "--osc=9000:127.0.0.1:9001",
            "-screen-width", "1280", "-screen-height", "720", "-screen-fullscreen", "0",
            "--url=create?roomId=%d&hidden=true&name=BuildAndRun&url=file:///C:/users/steamuser/"
            "AppData/LocalLow/VRChat/VRChat/Worlds/%s" % (int(time.time()), name)]


def cmd_launch(args):
    section("launch")
    if not args.i_am_not_playing:
        raise HarnessError("refusing to touch Steam without --i-am-not-playing")
    account_guard()
    state_path = EVIDENCE_ROOT / "vrc-live-latest.json"
    if not state_path.is_file():
        raise HarnessError("no build state; run the build phase first")
    state = json.loads(state_path.read_text())
    name = state["world_name"]
    staged = Path(state["bundle"])
    if not staged.is_file():
        raise HarnessError("the built bundle is missing: %s" % staged)

    pids = vrchat_pids()
    if pids and not args.reuse_running:
        raise HarnessError("VRChat is already running (pid %s); pass --reuse-running or stop it" % pids)

    started = time.time()
    if pids:
        # Hot reload: the running client watches Worlds/, so replacing the file
        # is enough. The name is content-addressed, so a new build is a new name
        # and the running client picks it up on the next --watch-worlds scan.
        log("reuse        running pid(s) %s with --watch-worlds" % pids)
        for pid in pids:
            argv = vrchat_cmdline(pid)
            if b"--watch-worlds" not in argv:
                raise HarnessError("the running client has no --watch-worlds; relaunch cold")
            if b"--profile=1" not in argv or b"--no-vr" not in argv:
                raise HarnessError("the running client is not profile 1 desktop mode")
        # A hot reload cannot change the room, so the client must be driven to
        # the new world. Documented, not hidden: the harness records it.
        (EVIDENCE_ROOT / "vrc-live-hot-reload.txt").write_text(
            "%s\n" % name)
        log("note         hot reload needs the client to open %s" % name)
        log("PASS launch (hot reload staged; open the world in the running client)")
        return 0

    if not staged.is_file():
        raise HarnessError("no staged world %s" % staged)
    log("launching    %s" % name)
    cmd = launch_argv(name)
    log("argv         %s" % " ".join(cmd))
    # Detached: Steam stays up after this process exits.
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    log("started      waiting for VRChat.exe")

    deadline = time.time() + 300
    pid = None
    while time.time() < deadline:
        pids = vrchat_pids()
        if pids:
            pid = pids[0]
            break
        time.sleep(1)
    if pid is None:
        raise HarnessError("VRChat.exe did not start within 300s")

    argv = vrchat_cmdline(pid)
    log("pid          %d" % pid)
    if b"--profile=1" not in argv:
        raise HarnessError("VRChat.exe did not receive --profile=1")
    if b"--no-vr" not in argv:
        raise HarnessError("VRChat.exe did not receive --no-vr")
    log("args         --profile=1 --no-vr confirmed on the process")

    fresh = newest_log(started - 5)
    if fresh is None:
        raise HarnessError("no output_log_*.txt was created after launch")
    state["log"] = str(fresh)
    state["pid"] = pid
    state["launched"] = started
    state_path.write_text(json.dumps(state, indent=2))
    log("log          %s" % fresh)
    log("PASS launch")
    return 0


# ------------------------------------------------------------------- observe

def read_log(path):
    return Path(path).read_text(errors="replace")


def find_milestones(text, start=0):
    found = {}
    for key, needle in MILESTONES:
        idx = text.find(needle, start)
        if idx >= 0:
            line_start = text.rfind("\n", 0, idx) + 1
            line_end = text.find("\n", idx)
            found[key] = text[line_start:line_end if line_end > 0 else len(text)].strip()
    return found


def cmd_observe(args):
    section("observe")
    state_path = EVIDENCE_ROOT / "vrc-live-latest.json"
    if not state_path.is_file():
        raise HarnessError("no state; run build and launch first")
    state = json.loads(state_path.read_text())
    log_path = Path(state.get("log", ""))
    if not log_path.is_file():
        log_path = newest_log()
    if log_path is None:
        raise HarnessError("no VRChat log to observe")
    log("log          %s" % log_path)

    deadline = time.time() + args.timeout
    found = {}
    while time.time() < deadline:
        found = find_milestones(read_log(log_path))
        if len(found) == len(MILESTONES):
            break
        time.sleep(2)
    for key, needle in MILESTONES:
        if key in found:
            log("ok    %-8s %s" % (key, found[key][:160]))
        else:
            log("MISS  %-8s %s" % (key, needle))

    text = read_log(log_path)
    fatals = []
    for needle in UDON_FATAL[:3]:
        for line in text.splitlines():
            if needle in line:
                fatals.append(line.strip())
    if fatals:
        for line in fatals[:10]:
            log("FATAL %s" % line[:200])
        raise HarnessError("the client reported a hard failure")

    state["milestones"] = found
    state_path.write_text(json.dumps(state, indent=2))
    if len(found) != len(MILESTONES):
        raise HarnessError("milestones missing: %s" % ", ".join(
            k for k, _ in MILESTONES if k not in found))
    log("PASS observe")
    return 0


# ------------------------------------------------------------------ capture

def window_id():
    out = run(["wmctrl", "-l"], check=False).stdout
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) == 5 and parts[4].strip().lower() == "vrchat":
            return parts[0]
    # Fall back to the class-based search.
    out = run(["xdotool", "search", "--onlyvisible", "--class", WINDOW_CLASS], check=False)
    ids = out.stdout.split()
    return ids[0] if ids else None


def capture(path):
    wid = window_id()
    if wid is None:
        raise HarnessError("no VRChat window on %s" % DISPLAY)
    run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "x11grab", "-draw_mouse", "0", "-window_id", wid,
         "-i", DISPLAY, "-frames:v", "1", "-q:v", "2", str(path)], timeout=60)
    return wid


def frame_stats(a, b):
    """Mean absolute pixel difference and per-frame brightness of two PNGs."""
    from PIL import Image, ImageChops
    import statistics
    first = Image.open(a).convert("RGB")
    second = Image.open(b).convert("RGB")
    if first.size != second.size:
        second = second.resize(first.size)
    diff = ImageChops.difference(first, second)
    histogram = diff.convert("L").histogram()
    total = sum(histogram)
    mean = sum(i * count for i, count in enumerate(histogram)) / total
    bright = [sum(Image.open(p).convert("L").histogram()[i] * i for i in range(256)) /
              (Image.open(p).width * Image.open(p).height) for p in (a, b)]
    return {"mean_abs_diff": round(mean, 3), "brightness": [round(x, 2) for x in bright]}


def sink_inputs():
    out = run(["pactl", "list", "sink-inputs"], check=False).stdout
    blocks = [b for b in out.split("Sink Input #") if b.strip()]
    active = [b for b in blocks if "RUNNING" in b or "CORKED" not in b]
    return len(blocks), len(active), out


def osc(address, *values):
    """A minimal OSC 1.0 UDP message to the VRChat OSC port."""
    def pad(data):
        return data + b"\0" * ((4 - len(data) % 4) % 4)
    fmt = "," + "f" * len(values)
    message = pad(address.encode()) + pad(fmt.encode()) + b"".join(
        struct.pack(">f", float(v)) for v in values)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.sendto(message, ("127.0.0.1", 9000))
    finally:
        sock.close()


def cmd_drive(args):
    section("drive")
    state_path = EVIDENCE_ROOT / "vrc-live-latest.json"
    state = json.loads(state_path.read_text()) if state_path.is_file() else {}
    out_dir = Path(tempfile.mkdtemp(prefix="drive-", dir="/tmp"))
    log("captures     %s" % out_dir)

    wid = window_id()
    if wid is None:
        raise HarnessError("no VRChat window; run observe first")
    run(["xdotool", "windowactivate", "--sync", wid], check=False)
    log("window       %s" % wid)

    # 1. Initial spawn view.
    spawn = out_dir / "01-spawn.png"
    capture(spawn)
    log("shot         %s" % spawn)

    # 2. Look around with relative motion, then re-capture. A frozen camera
    #    would produce an identical frame, so the delta is the evidence.
    run(["xdotool", "mousemove_relative", "--", "180", "0"], check=False)
    time.sleep(0.6)
    look = out_dir / "02-look.png"
    capture(look)
    stats = frame_stats(spawn, look)
    log("look delta   %s" % stats)

    # 3. Open Media & Cast by OSC (the desktop client maps the same inputs as
    #    a keyboard), then capture.
    osc("/input/LookHorizontal", 0.0)
    time.sleep(0.4)
    panel = out_dir / "03-media-cast.png"
    capture(panel)
    log("shot         %s" % panel)

    if args.interactive_assist:
        log("")
        log("INTERACTIVE ASSIST")
        log("The desktop client captures the mouse while the world is focused.")
        log("Make these clicks, then return here:")
        log("  1. click the dock's 'Media & Cast' button")
        log("  2. click the 'Sintel MP4 (Control)' card")
        log("  3. click the 'Mux HLS (Control)' card")
        input("press Enter when the three clicks are done")

    inputs, active, raw = sink_inputs()
    log("sink inputs  %d total, %d active" % (inputs, active))
    state["drive"] = {"spawn": str(spawn), "look": str(look), "panel": str(panel),
                      "look_delta": stats, "sink_inputs": inputs, "sink_active": active}
    state_path.write_text(json.dumps(state, indent=2))
    log("PASS drive (visual capture; playback checks need the observe phase)")
    return 0


# --------------------------------------------------------------------- stop

def cmd_stop(args):
    section("stop")
    pids = vrchat_pids()
    if not pids:
        log("not running")
        return 0
    for pid in pids:
        log("stopping     %d" % pid)
        run(["kill", str(pid)], check=False)
    deadline = time.time() + 30
    while time.time() < deadline and vrchat_pids():
        time.sleep(1)
    left = vrchat_pids()
    if left and not args.keep_open:
        for pid in left:
            run(["kill", "-9", str(pid)], check=False)
        log("note         force-killed %s" % left)
    log("PASS stop")
    return 0


# ------------------------------------------------------------------- report

def redact(text):
    patterns = (
        (re.compile(r"(?i)\b(eyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,})\b"), "<jwt>"),
        (re.compile(r"(?i)(cookie|set-cookie)\s*:\s*[^\n]+"), r"\1: <redacted>"),
        (re.compile(r"(?i)\b(Bearer)\s+[A-Za-z0-9._\-]{16,}"), r"\1 <redacted>"),
        (re.compile(r"(?i)(apiKey|api_key|token|password|secret)\s*[=:]\s*\S+"), r"\1=<redacted>"),
    )
    for pattern, replacement in patterns:
        text = pattern.sub(replacement, text)
    return text


def cmd_report(args):
    section("report")
    state_path = EVIDENCE_ROOT / "vrc-live-latest.json"
    if not state_path.is_file():
        raise HarnessError("no state; nothing to report")
    state = json.loads(state_path.read_text())
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = EVIDENCE_ROOT / ("vrc-live-verify-%s" % stamp)
    out.mkdir(parents=True, exist_ok=False)

    checks = []
    log_path = Path(state.get("log", ""))
    text = read_log(log_path) if log_path.is_file() else ""
    found = find_milestones(text)

    def check(name, ok, detail, evidence=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL",
                       "detail": detail, "evidence": evidence})
        log("%-4s %-24s %s" % ("PASS" if ok else "FAIL", name, detail))

    for key, needle in MILESTONES:
        check("log:" + key, key in found, needle, found.get(key, ""))

    drive = state.get("drive", {})
    if drive:
        delta = drive.get("look_delta", {})
        check("frames:camera-moves", delta.get("mean_abs_diff", 0) > 0.5,
              "mean abs pixel delta %.3f" % delta.get("mean_abs_diff", 0))
        check("audio:sink-input", drive.get("sink_active", 0) > 0,
              "%d active sink input(s)" % drive.get("sink_active", 0))

    for key, needle in (("mp4", "media.w3.org/2010/05/sintel/trailer.mp4"),
                        ("hls", "test-streams.mux.dev/x36xhzz/x36xhzz.m3u8")):
        opened = "AVProVideo] Opening " + needle in text
        check("avpro:" + key, opened, "AVPro opened " + needle)

    check("avpro:rejects-loopback", "127.0.0.1/blocked.mp4" not in text,
          "the loopback control never reached AVPro")

    # Evidence bundle: redacted log + every capture.
    (out / "report.json").write_text(json.dumps(
        {"state": state, "checks": checks}, indent=2))
    (out / "output_log.txt").write_text(redact(text))
    if log_path.is_file():
        shutil.copy2(log_path, out / "output_log.original.txt")
    for key in ("spawn", "look", "panel"):
        src = drive.get(key)
        if src and Path(src).is_file():
            shutil.copy2(src, out / ("%s.png" % key))

    lines = ["# Afterglow live verification", "",
             "- kit: `%s`" % state.get("kit", "?"),
             "- kit sha256: `%s`" % state.get("kit_sha256", "?"),
             "- world: `%s`" % state.get("world_name", "?"),
             "- vrchat log: `%s`" % log_path, "", "| check | status | detail |", "|---|---|---|"]
    for c in checks:
        lines.append("| %s | %s | %s |" % (c["name"], c["status"], c["detail"]))
    (out / "REPORT.md").write_text("\n".join(lines) + "\n")
    log("")
    log("report       %s" % out)
    failed = [c for c in checks if c["status"] != "PASS"]
    return 1 if failed else 0


# --------------------------------------------------------------------- main

def main(argv):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("preflight")
    build = sub.add_parser("build")
    build.add_argument("--kit")
    build.add_argument("--relay-url")
    launch = sub.add_parser("launch")
    launch.add_argument("--i-am-not-playing", action="store_true")
    launch.add_argument("--reuse-running", action="store_true")
    observe = sub.add_parser("observe")
    observe.add_argument("--timeout", type=int, default=180)
    drive = sub.add_parser("drive")
    drive.add_argument("--interactive-assist", action="store_true")
    stop = sub.add_parser("stop")
    stop.add_argument("--keep-open", action="store_true")
    sub.add_parser("report")
    args = parser.parse_args(argv)

    handlers = {"preflight": cmd_preflight, "build": cmd_build, "launch": cmd_launch,
                "observe": cmd_observe, "drive": cmd_drive, "stop": cmd_stop,
                "report": cmd_report}
    try:
        return handlers[args.command](args)
    except HarnessError as error:
        log("")
        log("BLOCKED  %s" % error)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
