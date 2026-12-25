"""A self-hosted MediaMTX relay.

MediaMTX is one static binary. This adapter provisions a route per cast through
its API, and it is the only authority for the credentials: MediaMTX calls back
to an HTTP endpoint on every publish and every read, and this module answers
from an in-memory registry. No credential is ever written to MediaMTX's
configuration file.

Every listener binds to 127.0.0.1. Nothing here is reachable from outside the
host, and the adapter refuses an endpoint that is not loopback.

"""
import hmac
import json
import secrets
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Optional
from urllib.parse import parse_qs, urlparse

from .. import route
from ..relay import spawn_publisher


@dataclass(frozen=True)
class MediaMTXEndpoints:
    """Where the relay listens. Every value must be loopback."""
    api: str        # http://127.0.0.1:19997
    rtmp: str       # rtmp://127.0.0.1:19350
    hls: str        # http://127.0.0.1:18880
    auth: str       # http://127.0.0.1:19998/auth


@dataclass
class _Grant:
    session_id: str
    publish_user: str
    publish_pass: str
    read_pass: str
    expires_at: float


def _loopback(url: str) -> bool:
    host = urlparse(url).hostname or ""
    return host in ("127.0.0.1", "::1", "localhost")


class GrantRegistry:
    """The only authority for who may publish and who may read.

    A grant lives exactly as long as its cast. Revoking one makes every
    subsequent publish and read fail immediately, because the decision is made
    here on every request rather than cached in the relay.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._lock = threading.RLock()
        self._grants: dict = {}

    def issue(self, session_id: str, lifetime: float):
        grant = _Grant(
            session_id=session_id,
            publish_user="host",
            publish_pass=secrets.token_urlsafe(24),
            read_pass=secrets.token_urlsafe(24),
            expires_at=self._clock() + lifetime,
        )
        with self._lock:
            self._grants[session_id] = grant
        return grant

    def revoke(self, session_id: str) -> None:
        with self._lock:
            self._grants.pop(session_id, None)

    def authorize(self, action: str, path: str, user: str, password: str) -> bool:
        with self._lock:
            grant = self._grants.get(path)
            if grant is None:
                return False
            if self._clock() >= grant.expires_at:
                del self._grants[path]
                return False
            if action == "publish":
                return (hmac.compare_digest(user, grant.publish_user) and
                        hmac.compare_digest(password, grant.publish_pass))
            if action in ("read", "playback"):
                return hmac.compare_digest(password, grant.read_pass)
            return False

    def live(self) -> list:
        with self._lock:
            return [g.session_id for g in self._grants.values()
                    if self._clock() < g.expires_at]


class _AuthHandler(BaseHTTPRequestHandler):
    registry: GrantRegistry = None  # set by the server

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8", "replace"))
        except (ValueError, UnicodeDecodeError):
            payload = {}
        user = payload.get("user") or ""
        password = payload.get("password") or ""
        # HLS carries the credentials in the query string rather than in the
        # fields, so both places are read.
        if not password and payload.get("query"):
            query = parse_qs(payload["query"])
            user = (query.get("user") or [user])[0]
            password = (query.get("pass") or [password])[0]
        allowed = self.server.registry.authorize(
            payload.get("action") or "", payload.get("path") or "", user, password)
        # The provisioning API is behind the same callback. It is allowed from
        # loopback only, which is also where its listener is bound.
        if (payload.get("action") == "api" and
                (payload.get("ip") or "") in ("127.0.0.1", "::1")):
            allowed = True
        self.send_response(200 if allowed else 401)
        self.end_headers()
        self.wfile.write(b"ok" if allowed else b"denied")

    def log_message(self, *args):
        pass


def validate_endpoints(section: dict):
    """A route for the loopback test relay, from a configuration section.

    This profile exists so the packaged companion can be exercised against a
    relay on this machine, through the same controller the production profile
    uses. Every endpoint must be loopback: a profile that pointed elsewhere
    would be a production profile with a test name.

    Returns (route, problems). Problems are plain sentences.
    """
    problems = []
    values = {name: str(section.get(name, ""))
              for name in ("api", "rtmp", "hls", "auth")}
    for name, value in values.items():
        if not value:
            problems.append("the %s endpoint is not set" % name)
        else:
            parsed = urlparse(value)
            if (parsed.hostname != "127.0.0.1" or not parsed.port or parsed.username or parsed.password
                or parsed.scheme != ("rtmp" if name=="rtmp" else "http")
                or parsed.path != ("/auth" if name=="auth" else "") or parsed.query or parsed.fragment):
                problems.append(name+" must be an explicit loopback endpoint")
    if problems:
        return None, problems
    return MediaMTXEndpoints(**values), []


def build_route(section):
    endpoints, problems = validate_endpoints(section)
    if problems:
        return None, problems
    policy = route.RoutePolicy(distinct_privileges=True, encrypted_ingestion=True,
                               documented_adapter=True, read_only_view=True)
    return MediaMTXRelay(endpoints, policy, auth_port=urlparse(endpoints.auth).port or 19998), []


class MediaMTXRelay:
    """The Relay protocol, backed by a local MediaMTX and a grant registry."""

    def __init__(self, endpoints: MediaMTXEndpoints, policy=None,
                 registry: Optional[GrantRegistry] = None,
                 publisher: tuple = ("python3", "-m", "C.publishers.ffmpeg_rtmp"),
                 spawn: Optional[Callable] = None,
                 auth_port: int = 19998,
                 clock: Callable[[], float] = time.monotonic):
        for label, value in (("api", endpoints.api), ("rtmp", endpoints.rtmp),
                             ("hls", endpoints.hls), ("auth", endpoints.auth)):
            if not _loopback(value):
                raise route.RelayError("%s is not loopback: %s" % (label, value))
        self.endpoints = endpoints
        self.policy = policy or route.RoutePolicy()
        self.registry = registry or GrantRegistry(clock)
        self._publisher_cmd = publisher
        self._spawn = spawn or subprocess.Popen
        self._clock = clock
        self._session = None
        self._grant = None
        self._publisher = None
        self._retired = set()
        self._lock = threading.RLock()
        self._server = ThreadingHTTPServer(("127.0.0.1", auth_port), _AuthHandler)
        self._server.registry = self.registry
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        name="afterglow-auth", daemon=True)
        self._thread.start()

    # --------------------------------------------------------------- session

    @property
    def session(self):
        return self._session

    def open(self, profile=None) -> route.ViewerSession:
        self.policy.enable()
        with self._lock:
            if self._session is not None and not route.expired(self._session, self._clock()):
                return self._session
            session_id = route.new_session_id()
            while session_id in self._retired:
                session_id = route.new_session_id()
            grant = self.registry.issue(session_id, 6 * 3600.0)
            view_url = "%s/%s/index.m3u8?user=viewer&pass=%s" % (
                self.endpoints.hls, session_id, grant.read_pass)
            self._session = route.ViewerSession(
                session_id=session_id, view_url=view_url,
                expires_at=self._clock() + 6 * 3600.0)
            self._grant = grant
            return self._session

    def start(self, media_pipe) -> None:
        if self._session is None or self._grant is None:
            raise route.RelayError("no viewing session")
        if self._publisher is not None and self._publisher.poll() is None:
            return
        # The publish credential travels in the URL because RTMP has nowhere
        # else to put it. See the module docstring.
        push = "%s/%s?user=%s&pass=%s" % (
            self.endpoints.rtmp, self._session.session_id,
            self._grant.publish_user, self._grant.publish_pass)
        credential = self._grant.publish_pass.encode()
        self._publisher=spawn_publisher(self._spawn,media_pipe,credential,push,self._session.session_id)

    def ready(self) -> bool:
        if self._session is None or route.expired(self._session, self._clock()):
            return False
        return self._publisher is not None and self._publisher.poll() is None

    def published(self) -> bool:
        """The relay itself says the path is receiving, not just the process."""
        if self._session is None:
            return False
        try:
            with urllib.request.urlopen(
                    self.endpoints.api + "/v3/paths/list", timeout=3) as response:
                data = json.loads(response.read().decode())
        except (urllib.error.URLError, OSError, ValueError):
            return False
        for item in data.get("items", []):
            # A dynamic path is named by the publisher, so its config name is
            # "all_others" and the real name is in "name".
            if item.get("name") == self._session.session_id:
                return bool(item.get("ready"))
        return False

    def stop(self) -> None:
        proc, self._publisher = self._publisher, None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(6)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    def revoke(self) -> bool:
        """Retire the grant first, so a late publisher is refused at once."""
        with self._lock:
            session = self._session
            if session is None:
                return True
            self.registry.revoke(session.session_id)
            self._retired.add(session.session_id)
            self._session = None
            self._grant = None
            self.stop()
            return True

    def close(self) -> None:
        self.stop()
        self._server.shutdown()
        self._server.server_close()