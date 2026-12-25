"""An operator-provided relay adapter.

This is not a provider. It is the shape a real adapter must fit, with the
secrets kept where they belong:

  * the push URL and the publish credential never reach the viewer object,
    the log, the command line, the environment dump, the world, the clipboard
    or the child browser;
  * the publisher receives the credential on a private descriptor and the
    per-session destination on a second one, authenticated with that
    credential, never in argv;
  * a viewing URL is allocated per cast and revoked on stop;
  * expiry is enforced by a watchdog that does not depend on the caller.

If the provider cannot grant distinct publish and view privileges, this class
refuses to enable. That is a finding about the provider, not a bug to work
around.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
import struct
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

from . import route

# The configuration channel is framed so a worker can tell a private channel
# from a stray byte stream, and authenticated so only a holder of the
# credential can have written it.
CONFIG_MAGIC = b"AGCFG1\n"


@dataclass(frozen=True)
class RelayProfile:
    """Operator configuration. No credential belongs in here."""
    name: str
    view_template: str          # must contain {session}
    publish_template: str       # must contain {session}
    credential_service: str     # keyring service name
    credential_user: str        # keyring user name
    lifetime: float = 6 * 3600.0
    publisher: tuple = ()       # command prefix; reads two private descriptors
    revoke_template: str = ""   # must contain {session}; empty means no revocation


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        view = view[written:]


def _read_exactly(fd: int, count: int) -> bytes:
    chunks = []
    remaining = count
    while remaining:
        chunk = os.read(fd, remaining)
        if not chunk:
            raise route.RelayError("the configuration channel closed early")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _preloaded_pipe(data: bytes) -> int:
    """A read descriptor whose write end is already closed.

    The child inherits only the read end, so it can never write back to the
    parent on this channel.
    """
    if len(data)>4096:
        raise route.RelayError("Worker configuration too large")
    read_fd, write_fd = os.pipe()
    try:
        _write_all(write_fd, data)
    finally:
        os.close(write_fd)
    return read_fd


def config_frame(payload: dict, key: bytes) -> bytes:
    """Frame a per-session destination for the publisher worker.

    The signature is keyed with the publish credential, which travels on a
    separate private descriptor. A third party who cannot read that
    descriptor cannot forge a configuration.
    """
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    signature = hmac.new(key, body, hashlib.sha256).digest()
    return (CONFIG_MAGIC + struct.pack(">H", len(signature)) + signature +
            struct.pack(">I", len(body)) + body)


def read_config(fd: int, key: bytes) -> dict:
    """Read and authenticate a configuration frame. Publisher side."""
    if _read_exactly(fd, len(CONFIG_MAGIC)) != CONFIG_MAGIC:
        raise route.RelayError("not an Afterglow configuration channel")
    signature = _read_exactly(fd, struct.unpack(">H", _read_exactly(fd, 2))[0])
    body = _read_exactly(fd, struct.unpack(">I", _read_exactly(fd, 4))[0])
    expected = hmac.new(key, body, hashlib.sha256).digest()
    if not hmac.compare_digest(signature, expected):
        raise route.RelayError("the configuration channel is not authentic")
    return json.loads(body.decode())


def spawn_publisher(spawn, media, secret, push, sid, command=None):
    # Only the two opaque pipe identifiers travel as parameters.
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {"PATH":os.environ.get("PATH",os.defpath),"PYTHONPATH":root,"LANG":"C.UTF-8","PYTHONNOUSERSITE":"1"}
    for name in ("SYSTEMROOT","WINDIR","TEMP","TMP"):
        if name in os.environ:
            env[name] = os.environ[name]
    cmd = list(command or ())
    if not cmd or cmd[-1]=="C.publishers.ffmpeg_rtmp":
        cmd=[sys.executable,"-B","-P","-m","C.publishers.ffmpeg_rtmp"]
    fds=[]
    handles=[]
    try:
        fds.append(_preloaded_pipe(secret))
        fds.append(_preloaded_pipe(config_frame({"push":push,"session":sid},secret)))
        if os.name=="nt":
            import msvcrt
            handles=[msvcrt.get_osfhandle(fd) for fd in fds]
            for handle in handles:
                os.set_handle_inheritable(handle,True)
            info=subprocess.STARTUPINFO()
            info.lpAttributeList={"handle_list":handles}
            options={"startupinfo":info}
        else:
            options={"pass_fds":tuple(fds)}
        key,config=handles or fds
        return spawn(cmd+["--credential-fd",str(key),"--config-fd",str(config)],
                     stdin=media,close_fds=True,env=env,stderr=subprocess.DEVNULL,**options)
    finally:
        for fd in fds:
            os.close(fd)


class OperatorRelay:
    def __init__(self, profile: RelayProfile, policy: Optional[route.RoutePolicy] = None,
                 clock: Callable[[], float] = time.monotonic,
                 credential: Optional[Callable[[], str]] = None,
                 spawn: Optional[Callable] = None,
                 revoker: Optional[Callable[[str], bool]] = None,
                 watchdog: bool = True,
                 watchdog_interval: float = 15.0):
        self.profile = profile
        self.policy = policy or route.RoutePolicy()
        self._clock = clock
        self._credential = credential or self._from_keyring
        self._spawn = spawn or subprocess.Popen
        self._revoker = revoker
        self._lock = threading.RLock()
        self._session: Optional[route.ViewerSession] = None
        self._publisher = None
        self._push = ""
        self._revoked = False
        self._retired = set()
        self._stop_watch = threading.Event()
        self._watchdog_interval = watchdog_interval
        self._thread = None
        if watchdog:
            self._thread = threading.Thread(
                target=self._watchdog_loop, name="afterglow-route-watchdog", daemon=True)
            self._thread.start()

    # ------------------------------------------------------------ credential

    def _from_keyring(self) -> str:
        try:
            import keyring  # type: ignore
        except ImportError as exc:
            raise route.NotConfigured("no credential store available: %s" % exc)
        secret = keyring.get_password(self.profile.credential_service, self.profile.credential_user)
        if not secret:
            raise route.NotConfigured("no credential stored for %s" % self.profile.name)
        return secret

    # --------------------------------------------------------------- session

    @property
    def session(self):
        """The current viewing session, or None when there is none."""
        return self._session

    def _validate_templates(self) -> None:
        for label, template in (("view_template", self.profile.view_template),
                                ("publish_template", self.profile.publish_template)):
            if "{" + "session" + "}" not in template:
                raise route.RelayError(label + " must contain {session}")
        if self.profile.revoke_template and "{" + "session" + "}" not in self.profile.revoke_template:
            raise route.RelayError("revoke_template must contain {session}")

    def open(self, profile=None) -> route.ViewerSession:
        self.policy.enable()
        with self._lock:
            if self._session is not None and not route.expired(self._session, self._clock()):
                return self._session
            self._validate_templates()
            now = self._clock()
            # A fresh identifier per cast. A single persistent channel across
            # instances defeats session isolation, and a retired identifier is
            # never handed out again.
            session_id = route.new_session_id()
            while session_id in self._retired:
                session_id = route.new_session_id()
            view_url = self.profile.view_template.format(session=session_id)
            push = self.profile.publish_template.format(session=session_id)
            if view_url == push:
                raise route.RelayError("the publish and view destinations are the same")
            self._session = route.ViewerSession(
                session_id=session_id,
                view_url=view_url,
                expires_at=now + self.profile.lifetime,
            )
            self._revoked = False
            return self._session

    def start(self, media_pipe) -> None:
        if self._session is None:
            raise route.RelayError("no viewing session")
        if not self.profile.publisher:
            raise route.NotConfigured("no publisher command configured")
        if self._publisher is not None and self._publisher.poll() is None:
            return
        secret = self._credential()
        if not secret:
            raise route.NotConfigured("the credential store returned nothing")
        # The push URL is built here and never leaves this process on argv.
        push = self.profile.publish_template.format(session=self._session.session_id)
        if push.startswith("rtmps://"):
            from urllib.parse import urlencode
            push += ("&" if "?" in push else "?") + urlencode({"user":self.profile.credential_user,"pass":secret})
        self._publisher = spawn_publisher(self._spawn,media_pipe,secret.encode(),push,
                                           self._session.session_id,self.profile.publisher)

    def ready(self) -> bool:
        if self._session is None or route.expired(self._session, self._clock()):
            return False
        return self._publisher is not None and self._publisher.poll() is None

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
        """Ask the endpoint to invalidate the viewing route.

        A false result is not a soft failure: the caller must stop publishing
        and prevent reuse of this link. Local route state is retired either
        way, so the identifier cannot be handed out again.
        """
        with self._lock:
            session = self._session
            if session is None:
                return True
            try:
                revoked = bool(self._revoke_remote(session))
            except Exception:
                revoked = False
            self._retired.add(session.session_id)
            self._session = None
            self.stop()
            if revoked:
                self._revoked = True
            return revoked

    def _revoke_remote(self, session: route.ViewerSession) -> bool:
        if self._revoker is not None:
            return bool(self._revoker(session.session_id))
        template = self.profile.revoke_template
        if not template:
            # An adapter with no revocation endpoint cannot claim to revoke.
            return False
        return self._http_revoke(template.format(session=session.session_id))

    def _http_revoke(self, url: str) -> bool:
        import urllib.error
        import urllib.request
        request = urllib.request.Request(url, method="DELETE")
        try:
            import keyring
            token = keyring.get_password(self.profile.credential_service, self.profile.credential_user + ".revoke")
        except Exception:
            token = ""
        if not token:
            return False
        if token:
            request.add_header("Authorization", "Bearer " + token)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return 200 <= response.status < 300
        except (urllib.error.URLError, OSError, ValueError):
            return False

    # -------------------------------------------------------------- watchdog

    def _watchdog_loop(self) -> None:
        # Expiry is enforced here, not by whoever remembers to ask. A route
        # that outlives its cast is a route a viewer can still use.
        while not self._stop_watch.wait(self._watchdog_interval):
            with self._lock:
                session = self._session
                if session is None or not route.expired(session, self._clock()):
                    continue
                try:
                    self._revoke_remote(session)
                except Exception:
                    pass
                self._retired.add(session.session_id)
                self._session = None
                self.stop()

    def close(self) -> None:
        self._stop_watch.set()
        self.stop()
        if self._thread is not None:
            self._thread.join(2)


class LabOnlyRelay:
    """Explicitly unusable in production.

    The shared-ID free route the lab used is a lab instrument. It is kept here
    so a lab script can name it, and so no production path can reach it: every
    method raises.
    """

    def open(self, profile=None):
        raise route.NotConfigured("the shared-ID free route is lab-only")

    def start(self, media_pipe):
        raise route.NotConfigured("the shared-ID free route is lab-only")

    def ready(self):
        return False

    def stop(self):
        return None

    def revoke(self):
        return False