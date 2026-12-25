"""Shared relay config builder and validation-before-keyring setup persistence."""
import os
import re
import urllib.parse

POLICY_KEYS = ("distinct_privileges", "encrypted_ingestion", "documented_adapter", "read_only_view")
_DESTINATION = re.compile(r"\b(?:rtmps?|https?)://\S+", re.I)
_SECRET = re.compile(r"\b(?:pass|passwd|pwd|token|key|auth|secret|sig)=[^&\s]+", re.I)


def _safe(value) -> str:
    """Return an operator-safe sentence with URLs and credentials redacted."""
    text = _DESTINATION.sub("[redacted]", str(value))
    return _SECRET.sub(lambda m: m.group(0).split("=", 1)[0] + "=[redacted]", text)


def validate_templates(view_template: str, publish_template: str, revoke_template: str) -> None:
    """Pure template checks run before any OS keyring mutation."""
    if not publish_template.startswith("rtmps://"):
        raise ValueError("Ingest must start with rtmps:// (encrypted RTMP).")
    if not revoke_template.startswith("https://"):
        raise ValueError("Revocation endpoint must start with an https URL.")
    for value in (view_template, publish_template, revoke_template):
        parts = urllib.parse.urlsplit(value)
        host = parts.hostname or ""
        if (not host or "." not in host or parts.username or parts.password or parts.query
                or parts.fragment or "example" in host
                or host.endswith((".invalid", ".local", ".test"))
                or value.count("{session}") != 1 or "{session}" not in parts.path):
            raise ValueError("Use public https:// or rtmps:// URLs with exactly one {session} in the path and no query strings.")
    view = urllib.parse.urlsplit(view_template)
    if not re.fullmatch(r"[a-z0-9.-]+", view.netloc) or view.path not in ("/{session}/index.m3u8", "/hls/{session}/index.m3u8"):
        raise ValueError("The viewing path must be /hls/{session}/index.m3u8 or /{session}/index.m3u8.")


def build_relay_config(name, view_template, publish, revoke, policy, service="afterglow", user="host",
                       lifetime=None, full_encoder=False):
    """Single config-dict builder shared by CLI setup and the web onboarding card."""
    relay = {
        "name": name or "generic-rtmp",
        "view_template": view_template,
        "publish_template": publish,
        "revoke_template": revoke,
        "credential_service": service,
        "credential_user": user,
        "publisher": ["python3", "-m", "C.publishers.ffmpeg_rtmp"],
        "policy": dict(policy),
    }
    if lifetime is not None:
        relay["lifetime"] = lifetime
    encoder = ({"binary": "ffmpeg", "width": 1280, "height": 720, "fps": 30,
                "video_bitrate": "2500k", "audio_bitrate": "128k", "preset": "veryfast"}
               if full_encoder else
               {"width": 1280, "height": 720, "fps": 30,
                "video_bitrate": "2500k", "audio_bitrate": "128k"})
    probe = ({"binary": "ffprobe", "timeout": 20.0, "min_frames": 3} if full_encoder
             else {"timeout": 20.0, "min_frames": 3})
    return {"relay": relay, "encoder": encoder, "probe": probe}


def apply_web_setup(config_path, body, validate_config_fn, save_config_fn):
    """Validate templates and policy before keyring mutation; rollback on validate failure."""
    if not isinstance(body, dict):
        return False, {"ok": False, "status": 400, "error": "Invalid setup request."}
    mode = body.get("mode", "remote")
    try:
        if mode == "local":
            config = {
                "relay": {
                    "kind": "mediamtx",
                    "api": "http://127.0.0.1:19997",
                    "auth": "http://127.0.0.1:19998/auth",
                    "rtmp": "rtmp://127.0.0.1:19350",
                    "hls": "http://127.0.0.1:18880",
                }
            }
            validate_config_fn(config)
        else:
            view = str(body.get("view") or "").strip().rstrip("/")
            publish = str(body.get("publish") or "").strip()
            revoke = str(body.get("revoke") or "").strip()
            affirm = body.get("affirm") or {}
            if not view.startswith("https://"):
                return False, {"ok": False, "status": 400, "error": "Viewing domain must start with an https URL."}
            policy = {k: affirm.get(k) is True for k in POLICY_KEYS}
            if not all(policy.values()):
                return False, {"ok": False, "status": 400, "error": "Confirm all four relay safety statements before saving."}
            service = str(body.get("service") or "afterglow").strip() or "afterglow"
            user = str(body.get("user") or "host").strip() or "host"
            view_template = view + "/{session}/index.m3u8" if view.endswith("/hls") else view + "/hls/{session}/index.m3u8"
            publish_secret = str(body.get("publish_secret") or "")
            revoke_secret = str(body.get("revoke_secret") or "")
            try:
                validate_templates(view_template, publish, revoke)
            except ValueError as exc:
                return False, {"ok": False, "status": 400, "error": str(exc)}
            if not publish_secret or not revoke_secret or publish_secret == revoke_secret:
                return False, {"ok": False, "status": 400, "error": "Enter separate, non-empty publish and revocation credentials."}
            config = build_relay_config(
                str(body.get("name") or "generic-rtmp").strip() or "generic-rtmp",
                view_template, publish, revoke, policy, service=service, user=user,
                lifetime=21600, full_encoder=True)

        if mode != "local":
            try:
                import keyring
            except Exception:
                return False, {"ok": False, "status": 400, "error": "The OS keyring is not installed. Run setup from the launcher first."}
            prev_pub = keyring.get_password(service, user)
            prev_rev = keyring.get_password(service, user + ".revoke")
            keyring.set_password(service, user, publish_secret)
            keyring.set_password(service, user + ".revoke", revoke_secret)
            try:
                validate_config_fn(config)
            except Exception as exc:
                for uname, prev in ((user, prev_pub), (user + ".revoke", prev_rev)):
                    if prev is None:
                        try:
                            keyring.delete_password(service, uname)
                        except Exception:
                            pass
                    else:
                        keyring.set_password(service, uname, prev)
                return False, {"ok": False, "status": 400, "error": _safe(exc) or "Relay configuration was rejected."}
        else:
            validate_config_fn(config)
        save_config_fn(config_path, config)
        try:
            os.chmod(config_path, 0o600)
        except OSError:
            pass
        return True, None
    except Exception as exc:
        return False, {"ok": False, "status": 400, "error": _safe(exc)}
