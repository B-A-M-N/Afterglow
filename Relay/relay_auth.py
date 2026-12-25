#!/usr/bin/env python3
"""Afterglow production relay auth & revocation service (stdlib Python 3 + SQLite).

Two loopback-only HTTP listeners:
  1. AFTERGLOW_AUTH_ADDR   (default 127.0.0.1:19998) -> MediaMTX HTTP auth callback (POST /auth)
  2. AFTERGLOW_REVOKE_ADDR (default 127.0.0.1:19999) -> Caddy-proxied revocation API (DELETE /sessions/{sid})

Security invariants:
  * Publish credentials and revocation bearer tokens are independent >=16-char secrets.
  * Session IDs are validated strictly ([A-Za-z0-9_-]{12,128}) under path prefix `hls/<sid>`.
  * Revoked or expired session IDs are permanently retired in SQLite and can never be reused.
  * On DELETE /sessions/{sid} or TTL expiry, active RTMPS publisher connections and HLS
    sessions for `hls/<sid>` are kicked via MediaMTX's loopback v3 control API.
  * No credentials, bearer tokens, query strings, or full URLs are ever written to logs.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import signal
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PATH_RE = re.compile(r"^hls/([A-Za-z0-9_-]{12,128})$")
REVOKE_PATH_RE = re.compile(r"^/sessions/([A-Za-z0-9_-]{12,128})$")
MAX_BODY = 16 * 1024
LOOPBACK_IPS = frozenset({"127.0.0.1", "::1", "::ffff:127.0.0.1"})


def _parse_addr(value: str, default_port: int) -> tuple[str, int]:
    host, sep, port_s = value.rpartition(":")
    if not sep:
        return value or "127.0.0.1", default_port
    return host.strip("[]") or "127.0.0.1", int(port_s)


def _log(msg: str) -> None:
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    print(f"{ts} [afterglow-auth] {msg}", flush=True)


class SessionStore:
    """SQLite-backed grant & retirement store with thread-safe access."""

    def __init__(self, db_path: str, max_ttl: float) -> None:
        self.db_path = db_path
        self.max_ttl = max(1.0, float(max_ttl))
        self._lock = threading.RLock()
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS active ("
            "  sid TEXT PRIMARY KEY,"
            "  created_at REAL NOT NULL,"
            "  expires_at REAL NOT NULL"
            ")"
        )
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS retired ("
            "  sid TEXT PRIMARY KEY,"
            "  retired_at REAL NOT NULL"
            ")"
        )
        self._conn.commit()
        try:
            os.chmod(db_path, 0o600)
        except OSError:
            pass

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def allow_publish(self, sid: str, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        with self._lock:
            if self._conn.execute("SELECT 1 FROM retired WHERE sid = ?", (sid,)).fetchone():
                return False
            row = self._conn.execute("SELECT expires_at FROM active WHERE sid = ?", (sid,)).fetchone()
            if row is not None:
                if now >= float(row[0]):
                    self._retire_locked(sid, now)
                    return False
                # Reconnect within the original bounded lifetime is allowed; never extend TTL.
                return True
            self._conn.execute(
                "INSERT INTO active (sid, created_at, expires_at) VALUES (?, ?, ?)",
                (sid, now, now + self.max_ttl),
            )
            self._conn.commit()
            return True

    def allow_read(self, sid: str, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        with self._lock:
            if self._conn.execute("SELECT 1 FROM retired WHERE sid = ?", (sid,)).fetchone():
                return False
            row = self._conn.execute("SELECT expires_at FROM active WHERE sid = ?", (sid,)).fetchone()
            if row is None:
                return False
            if now >= float(row[0]):
                self._retire_locked(sid, now)
                return False
            return True

    def retire(self, sid: str, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock:
            self._retire_locked(sid, now)

    def _retire_locked(self, sid: str, now: float) -> None:
        self._conn.execute("DELETE FROM active WHERE sid = ?", (sid,))
        self._conn.execute(
            "INSERT OR IGNORE INTO retired (sid, retired_at) VALUES (?, ?)",
            (sid, now),
        )
        self._conn.commit()

    def reap_expired(self, now: float | None = None) -> list[str]:
        now = time.time() if now is None else now
        with self._lock:
            rows = self._conn.execute(
                "SELECT sid FROM active WHERE expires_at <= ?",
                (now,),
            ).fetchall()
            expired = [r[0] for r in rows]
            for sid in expired:
                self._retire_locked(sid, now)
            return expired


class MediaMTXKicker:
    """Kick active publisher connections and HLS sessions for a revoked path."""

    def __init__(self, api_base: str, timeout: float = 5.0) -> None:
        self.api_base = api_base.rstrip("/")
        self.timeout = timeout

    def _request_json(self, method: str, path: str) -> dict | None:
        req = urllib.request.Request(self.api_base + path, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
                return json.loads(raw.decode("utf-8")) if raw else {}
        except (urllib.error.URLError, OSError, ValueError):
            return None

    def kick_path(self, media_path: str) -> int:
        kicked = 0
        endpoints = (
            ("/v3/rtmps/conns/list?itemsPerPage=1000", "/v3/rtmps/conns/kick/"),
            ("/v3/rtmp/conns/list?itemsPerPage=1000", "/v3/rtmp/conns/kick/"),
            ("/v3/hls/sessions/list?itemsPerPage=1000", "/v3/hls/sessions/kick/"),
        )
        for list_ep, kick_prefix in endpoints:
            data = self._request_json("GET", list_ep)
            if not isinstance(data, dict):
                continue
            for item in data.get("items") or ():
                if not isinstance(item, dict):
                    continue
                if item.get("path") != media_path:
                    continue
                cid = item.get("id")
                if not cid:
                    continue
                if self._request_json("POST", kick_prefix + urllib.parse.quote(str(cid), safe="")) is not None:
                    kicked += 1
        return kicked


class RelayAuthApp:
    def __init__(
        self,
        *,
        publish_user: str,
        publish_secret: str,
        revoke_token: str,
        store: SessionStore,
        kicker: MediaMTXKicker,
    ) -> None:
        self.publish_user = publish_user
        self.publish_secret = publish_secret
        self.revoke_token = revoke_token
        self.store = store
        self.kicker = kicker

    def authorize_mediamtx(self, payload: dict) -> bool:
        action = str(payload.get("action") or "")
        ip = str(payload.get("ip") or "")
        protocol = str(payload.get("protocol") or "").lower()
        path = str(payload.get("path") or "")

        if action == "api":
            return ip in LOOPBACK_IPS

        match = PATH_RE.match(path)
        if not match:
            return False
        sid = match.group(1)

        if action == "publish":
            # MediaMTX reports protocol="rtmp" for both RTMP and RTMPS;
            # TLS is enforced by `rtmpEncryption: strict` in mediamtx-prod.yml.
            if protocol not in ("rtmp", "rtmps"):
                return False
            user = str(payload.get("user") or "")
            password = str(payload.get("password") or "")
            if not user or not password:
                qs = urllib.parse.parse_qs(str(payload.get("query") or ""), keep_blank_values=False)
                user = user or (qs.get("user") or [""])[0]
                password = password or (qs.get("pass") or [""])[0]
            user_ok = hmac.compare_digest(user, self.publish_user)
            pass_ok = hmac.compare_digest(password, self.publish_secret)
            if not (user_ok and pass_ok):
                return False
            ok = self.store.allow_publish(sid)
            if ok:
                _log(f"publish granted sid={sid[:8]}...")
            return ok

        if action == "read":
            if protocol != "hls":
                return False
            return self.store.allow_read(sid)

        return False

    def revoke_session(self, sid: str, auth_header: str) -> int:
        prefix = "Bearer "
        if not auth_header.startswith(prefix):
            return 403
        supplied = auth_header[len(prefix):].strip()
        if not supplied or not hmac.compare_digest(supplied, self.revoke_token):
            return 403
        self.store.retire(sid)
        kicked = self.kicker.kick_path(f"hls/{sid}")
        _log(f"revoked sid={sid[:8]}... kicked={kicked}")
        return 204


class _QuietThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _make_auth_handler(app: RelayAuthApp):
    class AuthHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass

        def _reply(self, code: int, body: bytes = b"") -> None:
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if body:
                self.wfile.write(body)

        def do_POST(self) -> None:
            if urllib.parse.urlsplit(self.path).path != "/auth":
                self._reply(404)
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                self._reply(400)
                return
            if length <= 0 or length > MAX_BODY:
                self._reply(400)
                return
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                self._reply(400)
                return
            if not isinstance(payload, dict):
                self._reply(400)
                return
            self._reply(200 if app.authorize_mediamtx(payload) else 401)

    return AuthHandler


def _make_revoke_handler(app: RelayAuthApp):
    class RevokeHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass

        def _reply(self, code: int, body: bytes = b"") -> None:
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if body:
                self.wfile.write(body)

        def do_GET(self) -> None:
            if urllib.parse.urlsplit(self.path).path == "/healthz":
                self._reply(200, b"ok\n")
                return
            self._reply(405)

        def do_DELETE(self) -> None:
            path = urllib.parse.urlsplit(self.path).path
            match = REVOKE_PATH_RE.match(path)
            if not match:
                self._reply(404)
                return
            code = app.revoke_session(match.group(1), self.headers.get("Authorization") or "")
            self._reply(code)

    return RevokeHandler


def main() -> int:
    publish_user = os.environ.get("AFTERGLOW_PUBLISH_USER", "host").strip() or "host"
    publish_secret = os.environ.get("AFTERGLOW_PUBLISH_SECRET", "").strip()
    revoke_token = os.environ.get("AFTERGLOW_REVOKE_TOKEN", "").strip()
    if len(publish_secret) < 16 or len(revoke_token) < 16:
        print("AFTERGLOW_PUBLISH_SECRET and AFTERGLOW_REVOKE_TOKEN must be >= 16 chars.", file=sys.stderr)
        return 2
    if hmac.compare_digest(publish_secret, revoke_token):
        print("AFTERGLOW_PUBLISH_SECRET and AFTERGLOW_REVOKE_TOKEN must be distinct.", file=sys.stderr)
        return 2

    auth_addr = _parse_addr(os.environ.get("AFTERGLOW_AUTH_ADDR", "127.0.0.1:19998"), 19998)
    revoke_addr = _parse_addr(os.environ.get("AFTERGLOW_REVOKE_ADDR", "127.0.0.1:19999"), 19999)
    mtx_addr = os.environ.get("AFTERGLOW_MTX_API_ADDR", "127.0.0.1:19997").strip()
    mtx_api = os.environ.get("AFTERGLOW_MTX_API", "").strip() or ("http" + "://" + mtx_addr)
    state_db = os.environ.get("AFTERGLOW_STATE_DB", "/opt/afterglow-relay/state.sqlite3").strip()
    max_ttl = float(os.environ.get("AFTERGLOW_MAX_TTL", "21600"))
    reap_interval = max(0.5, float(os.environ.get("AFTERGLOW_REAP_INTERVAL", "15")))

    store = SessionStore(state_db, max_ttl=max_ttl)
    kicker = MediaMTXKicker(mtx_api)
    app = RelayAuthApp(
        publish_user=publish_user,
        publish_secret=publish_secret,
        revoke_token=revoke_token,
        store=store,
        kicker=kicker,
    )

    auth_srv = _QuietThreadingHTTPServer(auth_addr, _make_auth_handler(app))
    revoke_srv = _QuietThreadingHTTPServer(revoke_addr, _make_revoke_handler(app))
    stop_event = threading.Event()

    def _reaper() -> None:
        while not stop_event.wait(reap_interval):
            try:
                for sid in store.reap_expired():
                    kicked = kicker.kick_path(f"hls/{sid}")
                    _log(f"expired sid={sid[:8]}... kicked={kicked}")
            except Exception as exc:  # noqa: BLE001
                _log(f"reaper error: {type(exc).__name__}")

    threads = [
        threading.Thread(target=auth_srv.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True, name="auth-http"),
        threading.Thread(target=revoke_srv.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True, name="revoke-http"),
        threading.Thread(target=_reaper, daemon=True, name="ttl-reaper"),
    ]
    for t in threads:
        t.start()

    def _stop(*_args) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    _log(f"listening auth={auth_addr[0]}:{auth_addr[1]} revoke={revoke_addr[0]}:{revoke_addr[1]} ttl={int(max_ttl)}s")

    try:
        while not stop_event.is_set():
            stop_event.wait(0.5)
    finally:
        auth_srv.shutdown()
        auth_srv.server_close()
        revoke_srv.shutdown()
        revoke_srv.server_close()
        store.close()
        _log("stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
