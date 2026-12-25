"""The companion entry point.

    python3 -m C.companion setup  --config companion.json
    python3 -m C.companion doctor --config companion.json
    python3 -m C.companion start  --config companion.json --source /path/clip.mp4

`setup` writes a configuration from answers. It records a viewing domain and
never a session URL or a credential: a session URL is allocated per cast and a
credential belongs in the keyring.

`doctor` names every reason the companion cannot start and exits 2 when there
is one. It never starts a process and never sends media. It also says which
policy flags are *declared* and which are *verified*: a declaration is what the
operator wrote, a verification needs a live provider and is reported as such.

`start` runs the cast through the one controller, supervises it, and stops the
publisher and revokes the viewing route when it ends.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import sys

from pathlib import Path
import importlib.util
from .application import Application
from .encoders.continuous import ContinuousConfig, ContinuousEncoder
from .probe import FfprobeMediaProbe
from .program import MediaSource, Program, ProgramError, summarize
from .relays import generic_rtmp


def load(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        doc = json.load(handle)
        if not isinstance(doc, dict) or any(not isinstance(doc.get(k, {}), dict) for k in ("relay","encoder","probe")):
            raise ProgramError("Expected JSON objects for relay, encoder and probe")
        return doc


def save(path: str, config: dict) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(config, handle, indent=2, sort_keys=True)
        handle.write("\n")


def build_route(config: dict):
    """The route for the configured relay profile. (route, problems).

    `kind` selects the profile. The default is the production one; the loopback
    test profile exists so the packaged companion can be exercised against a
    relay on this machine, through the same controller.
    """
    section = config.get("relay") or {}
    if str(section.get("kind") or "") == "mediamtx":
        from .relays import mediamtx
        return mediamtx.build_route(section)
    return generic_rtmp.build_route(section)


def _credential_present(profile) -> bool:
    try:
        import keyring  # type: ignore
    except ImportError:
        return False
    try:
        return bool(keyring.get_password(profile.credential_service, profile.credential_user))
    except Exception:  # noqa: BLE001 - a broken store is a setup error
        return False


def _ask(prompt: str, default: str = "") -> str:
    """One line of input, tolerating a closed stdin.

    Setup is also run from scripts and CI. A prompt that raises on EOF would
    turn a usable non-interactive path into a crash.
    """
    try:
        return input(prompt).strip()
    except EOFError:
        return default


def _yes(prompt: str) -> bool:
    """Explicit affirmation only. Anything else, including nothing, is no."""
    return _ask(prompt + " [y/N]: ").lower() in ("y", "yes")


def setup(config_path: str) -> int:
    """Write a configuration. A viewing domain, never a session or a secret."""
    print("Cast setup. Nothing here is a credential.")
    name = _ask("relay name [generic-rtmp]: ") or "generic-rtmp"
    view = _ask("viewing domain (for example https://live.example.invalid) ")
    if not view.startswith("https://"):
        print("the viewing domain must be HTTPS", file=sys.stderr)
        return 2
    view = view.rstrip("/")
    publish = _ask("ingest template, for example rtmps://ingest.example.invalid/live/{session}: ")
    revoke = _ask("revocation endpoint, or empty if the provider has none: ")
    service = _ask("keyring service [afterglow]: ") or "afterglow"
    user = _ask("keyring user [host]: ") or "host"
    # Each flag is a claim about the relay, and a claim nobody affirmed is not
    # a claim. They stay False until the operator says yes, out loud.
    policy = {
        "distinct_privileges": _yes(
            "the publish and view credentials are separate and distinct?"),
        "encrypted_ingestion": _yes(
            "ingest is encrypted (rtmps:// or an equivalent tunnel)?"),
        "documented_adapter": _yes(
            "the relay adapter is documented and covered by its contract tests?"),
        "read_only_view": _yes(
            "the viewing credential cannot publish, only read?"),
    }
    from .ui.onboarding import build_relay_config
    config = build_relay_config(name, view + "/{session}/index.m3u8", publish, revoke, policy,
                                service=service, user=user)
    save(config_path, config)
    print("wrote %s" % config_path)
    print("policy:", ", ".join("%s=%s" % item for item in sorted(policy.items())))

    # The secrets never touch the config file. They go straight to the OS
    # keyring, and a store that is not there is reported rather than faked.
    try:
        import getpass
        import keyring  # type: ignore
    except ImportError:
        keyring = None
    if keyring is None:
        print("keyring is not installed; store the credentials by hand:")
        print("  python3 -c \"import keyring,getpass; "
              "keyring.set_password(%r, %r, getpass.getpass())\"" % (service, user))
        print("  python3 -c \"import keyring,getpass; "
              "keyring.set_password(%r, %r, getpass.getpass())\"" % (service, user + ".revoke"))
        return 0
    for label, account in (("publish credential", user),
                           ("revocation bearer", user + ".revoke")):
        try:
            secret = getpass.getpass("%s for %s (empty to skip): " % (label, account))
        except (EOFError, KeyboardInterrupt):
            secret = ""
        if not secret:
            continue
        try:
            keyring.set_password(service, account, secret)
            print("stored %s in the keyring under %s/%s" % (label, service, account))
        except Exception as exc:  # noqa: BLE001 - reported, not swallowed
            print("could not store %s: %s" % (label, exc), file=sys.stderr)
    return 0


def validate(config):
    section = config.get("relay", {})
    if section.get("kind") == "mediamtx":
        from .relays.mediamtx import validate_endpoints
        errors = validate_endpoints(section)[1]
    else:
        profile, policy, errors = generic_rtmp.build(section)
        if not profile.revoke_template:
            errors.append("Revocation is required")
        if not profile.publish_template.startswith("rtmps://"):
            errors.append("Production requires RTMPS")
        from urllib.parse import urlsplit
        import re
        if profile.publisher != ("python3","-m","C.publishers.ffmpeg_rtmp"):
            errors.append("Use the built-in publisher")
        if not 60 <= profile.lifetime <= 86400:
            errors.append("Configure a bounded session lifetime")
        for value in (profile.view_template, profile.publish_template, profile.revoke_template):
            parts = urlsplit(value)
            if (not parts.hostname or "." not in parts.hostname or parts.username or parts.password
                or parts.query or parts.fragment or "example" in parts.hostname
                or parts.hostname.endswith((".invalid",".local",".test"))
                or value.count("{session}") != 1 or "{session}" not in parts.path):
                errors.append("Check the public transport templates")
        view = urlsplit(profile.view_template)
        if not re.fullmatch(r"[a-z0-9.-]+", view.netloc) or view.path not in ("/{session}/index.m3u8","/hls/{session}/index.m3u8"):
            errors.append("The viewing path must match the room")
        if not errors and not _credential_present(profile):
            errors.append("Store the operator credential in the OS keyring")
        if not errors:
            import keyring
            if not keyring.get_password(profile.credential_service,profile.credential_user+".revoke"):
                errors.append("Store a separate revocation credential")
    from .preflight import check_ffmpeg_codecs, find_ffmpeg
    ff_bin = find_ffmpeg()
    if not ff_bin:
        errors.append("ffmpeg is missing")
    else:
        ff_caps = check_ffmpeg_codecs(ff_bin)
        if not ff_caps["ok"]:
            errors.append(str(ff_caps["error"]))
    for module in ("av","numpy","playwright"):
        if not importlib.util.find_spec(module):
            errors.append("Install " + module)
    if config.get("encoder",{}).get("binary","ffmpeg") != "ffmpeg":
        errors.append("Use the installed ffmpeg command")
    if errors:
        raise ProgramError(" / ".join(errors))
    return ContinuousEncoder(ContinuousConfig(**config.get("encoder", {})))


def doctor(config_path):
    try:
        cfg = load(config_path)
        validate(cfg)
        if cfg["relay"].get("kind") == "mediamtx":
            print("Loopback configuration OK. No external viewers.")
        else:
            print("Provider declarations present. Actual publish, view and revoke permissions unverified.")
        return 0
    except Exception as exc:
        print(str(exc) if isinstance(exc, ProgramError) else "Check configuration and dependencies", file=sys.stderr)
        return 2


def build_program(config_path):
    config = load(config_path)
    encoder = validate(config)
    route, problems = build_route(config)
    if problems:
        raise ProgramError(" / ".join(problems))
    try:
        probe = FfprobeMediaProbe(lambda: route.session.view_url if route.session else "",
                                  **config.get("probe", {}))
        return Program(encoder, route, probe, ready_timeout=probe.timeout), probe
    except Exception:
        route.close()
        raise


def create_application(path):
    return Application(*build_program(path), source_poll=.15)


def start(config_path, source, label, link_file=None):
    if not os.path.isfile(source):
        raise ProgramError("Select an existing file")
    app = create_application(config_path)
    def interrupt(*_):
        app.program.cancel.set()
    previous = {}
    link_created = False
    success = False
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            previous[sig] = signal.signal(sig, interrupt)
        app.start()
        if link_file:
            fd = os.open(link_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            link_created = True
            with os.fdopen(fd, "w") as f:
                f.write(app.program.route.session.view_url)
        print("Ready", flush=True)
        app.go_live(MediaSource(os.path.abspath(source), "file", True, label or "Local video"))
        print("Live", flush=True)
        status = app.supervise(on_event=lambda msg: print(msg, flush=True))
        success = status.stopped and not any("budget" in n for n in status.notes)
    finally:
        if link_created:
            Path(link_file).unlink(missing_ok=True)
        report = app.close()
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        print("Stopped. Revoked" if report.revoked_route else "Revocation unconfirmed", flush=True)
    return 0 if success and report.revoked_route and report.stopped_children and report.stopped_publisher else 1


def main(argv=None):
    parser = argparse.ArgumentParser(prog="afterglow-companion")
    parser.add_argument("command", choices=("setup","doctor","preflight","start","window"))
    parser.add_argument("--config", default="companion.json")
    parser.add_argument("--source", default="")
    parser.add_argument("--loopback", action="store_true", help="Set up the private developer relay profile")
    parser.add_argument("--label", default="")
    parser.add_argument("--link-file")
    parser.add_argument("--authorized", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "setup":
            if os.path.exists(args.config):
                raise ProgramError("Choose a new configuration file")
            if args.loopback:
                save(args.config,{"relay":{"kind":"mediamtx","api":"http://127.0.0.1:19997","auth":"http://127.0.0.1:19998/auth","rtmp":"rtmp://127.0.0.1:19350","hls":"http://127.0.0.1:18880"}})
                return 0
            return setup(args.config)
        if args.command == "doctor":
            return doctor(args.config)
        if args.command == "preflight":
            from .preflight import run_preflight
            report = run_preflight(check_chromium=True)
            print(json.dumps(report, indent=2))
            return 0 if report["ok"] else 2
        if args.command == "window":
            from .ui.web import main as window
            os.environ["AFTERGLOW_CONFIG"] = os.path.abspath(args.config)
            return window([args.source] if args.source else [])
        if not args.authorized:
            raise ProgramError("Confirm you have permission to share with --authorized")
        return start(args.config,args.source,args.label,args.link_file)
    except Exception as exc:
        print(str(exc) if isinstance(exc, ProgramError) else "Startup failed (" + type(exc).__name__ + ")",file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
