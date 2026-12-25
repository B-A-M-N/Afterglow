"""The control channel between the window and the overlay.

The overlay is a separate process and cannot call into the companion. It needs
to ask for status, start a cast, stop one, and be told when the state changes.
That is this module.

Transport:

  * Linux and macOS: a Unix domain socket in a private directory. No TCP port is
    opened anywhere, because opening one is an exposure even on loopback.
  * Windows: a named pipe with a current-user-only SDDL DACL and per-run token
    authentication.

Authentication: the server generates a token per run, writes it to a file mode
0600 in the same private directory, and refuses any connection that does not
present it as its first message. A socket in a 0700 directory is not reachable
by another user, and the token is a second barrier for anything that is.

The protocol is newline-delimited JSON. One request, one response, then the
connection closes. There is no session to keep alive and no state to leak.
"""
from __future__ import annotations

import json
import hashlib
import hmac
import os
import socket
import stat
import sys
import threading
from typing import Callable, Dict, Optional

TOKEN_BYTES = 32
MAX_MESSAGE = 64 * 1024


class IpcError(Exception):
    """The control channel refused or failed. The reason is safe to show."""


class NotSupported(IpcError):
    """This transport is not available on this platform."""


def private_dir(path: str) -> str:
    """A directory only this user can enter, created if needed."""
    os.makedirs(path, mode=0o700, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def write_token(directory: str, token: str) -> str:
    """Store the token where only this user can read it."""
    path = os.path.join(directory, "token")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(token + "\n")
    os.chmod(path, 0o600)
    return path


def read_token(directory: str) -> str:
    path = os.path.join(directory, "token")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            token = handle.read().strip()
    except OSError as exc:
        raise IpcError("no token in %s: %s" % (directory, exc))
    if not token:
        raise IpcError("the token file is empty")
    return token


def default_directory() -> str:
    """The per-user private directory for the control channel.

    Deterministic, so an external caller — the overlay, a hotkey helper — can
    find it without being told. A random temporary directory cannot be
    discovered, which made the channel unusable from outside the process.

    Override with AFTERGLOW_CONTROL_DIR for an isolated test.
    """
    override = os.environ.get("AFTERGLOW_CONTROL_DIR")
    if override:
        return override
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "Afterglow", "control")
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        return os.path.join(runtime, "afterglow-control")
    return os.path.join(os.path.expanduser("~"), ".local", "state",
                        "afterglow", "control")


class ControlServer:
    """One listener, one handler, one thread per connection."""

    def __init__(self, directory: str, handler: Callable[[str, dict], dict],
                 token: Optional[str] = None):
        self.directory = private_dir(directory)
        self.handler = handler
        self.token = token or _new_token()
        write_token(self.directory, self.token)
        self.path = os.path.join(self.directory, "control.sock")
        self._socket: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stopping = threading.Event()
        self._ready = threading.Event()
        self._start_error: Optional[Exception] = None
        self.connections = 0
        self.refused = 0

    # --------------------------------------------------------------- lifecycle

    def start(self) -> str:
        if sys.platform == "win32":
            self._ready.clear()
            self._start_error = None
            self._thread = threading.Thread(target=self._pipes, daemon=True,
                                            name="afterglow-control")
            self._thread.start()
            self._ready.wait(timeout=3.0)
            if self._start_error is not None:
                raise IpcError("failed to start control pipe: %s" % self._start_error)
            return _pipe_path(self.directory)
        if os.path.exists(self.path):
            os.unlink(self.path)
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(self.path)
        os.chmod(self.path, 0o600)
        sock.listen(4)
        sock.settimeout(0.5)
        self._socket = sock
        self._thread = threading.Thread(target=self._serve, daemon=True,
                                        name="afterglow-control")
        self._thread.start()
        return self.path

    def stop(self) -> None:
        self._stopping.set()
        sock, self._socket = self._socket, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=3)
            self._thread = None
        try:
            if os.path.exists(self.path):
                os.unlink(self.path)
        except OSError:
            pass

    # ---------------------------------------------------------------- serving

    def _pipes(self):
        import win32api, win32pipe as pipe, win32file as wf, win32security as sec, pywintypes
        # Only the current user may open this local, non-inheritable pipe.
        try:
            tok = sec.OpenProcessToken(win32api.GetCurrentProcess(), 8)
            try:
                sid = sec.ConvertSidToStringSid(sec.GetTokenInformation(tok, sec.TokenUser)[0])
            finally:
                win32api.CloseHandle(tok)
            attrs = pywintypes.SECURITY_ATTRIBUTES()
            attrs.SECURITY_DESCRIPTOR = sec.ConvertStringSecurityDescriptorToSecurityDescriptor(
                "D:P(A;;GA;;;" + sid + ")", sec.SDDL_REVISION_1)
        except Exception as exc:
            self._start_error = exc
            self._ready.set()
            return
        while not self._stopping.is_set():
            try:
                handle = pipe.CreateNamedPipe(
                    _pipe_path(self.directory),
                    pipe.PIPE_ACCESS_DUPLEX | 0x80000,
                    pipe.PIPE_TYPE_MESSAGE | pipe.PIPE_READMODE_MESSAGE | pipe.PIPE_NOWAIT | 8,
                    1, MAX_MESSAGE, MAX_MESSAGE, 500, attrs)
            except Exception as exc:
                if not self._ready.is_set():
                    self._start_error = exc
                    self._ready.set()
                return
            if not self._ready.is_set():
                self._ready.set()
            try:
                while not self._stopping.is_set():
                    try:
                        pipe.ConnectNamedPipe(handle, None)
                        break
                    except pywintypes.error as e:
                        if e.winerror == 535:  # ERROR_PIPE_CONNECTED
                            break
                        if e.winerror != 536:  # ERROR_PIPE_LISTENING
                            raise
                    self._stopping.wait(0.015)
                if self._stopping.is_set():
                    return
                self.connections += 1
                request = _win_read(handle)
                if not hmac.compare_digest(str(request.pop("token", "")), self.token):
                    self.refused += 1
                    wf.WriteFile(handle, b'{"ok":false,"error":"not authorised"}')
                else:
                    try:
                        reply = self.handler(request.get("command", ""), request)
                    except Exception as exc:  # noqa: BLE001 - reported, not crashed
                        err = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
                        wf.WriteFile(handle, err[:MAX_MESSAGE])
                    else:
                        data = json.dumps({"ok": True, "result": reply}).encode("utf-8")
                        if len(data) <= MAX_MESSAGE:
                            wf.WriteFile(handle, data)
                        else:
                            wf.WriteFile(handle, b'{"ok":false,"error":"response too large"}')
                try:
                    _win_read(handle, 1)
                except (OSError, ValueError, pywintypes.error, IpcError):
                    pass
            except (OSError, ValueError, pywintypes.error, IpcError):
                pass
            finally:
                try:
                    wf.CloseHandle(handle)
                except (OSError, pywintypes.error):
                    pass

    def _serve(self) -> None:
        while not self._stopping.is_set():
            sock = self._socket
            if sock is None:
                return
            try:
                conn, _ = sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,), daemon=True,
                             name="afterglow-control-conn").start()

    def _handle(self, conn: socket.socket) -> None:
        self.connections += 1
        try:
            conn.settimeout(10)
            hello = self._read(conn)
            if hello is None or hello.get("token") != self.token:
                self.refused += 1
                self._write(conn, {"ok": False, "error": "not authorised"})
                return
            # Acknowledge before the request is read, so the client knows it is
            # authorised and is not waiting on a reply that has not been sent.
            self._write(conn, {"ok": True})
            request = self._read(conn)
            if request is None:
                self._write(conn, {"ok": False, "error": "no request"})
                return
            command = request.get("command", "")
            if not isinstance(command, str) or not command:
                self._write(conn, {"ok": False, "error": "no command"})
                return
            try:
                result = self.handler(command, request)
            except Exception as exc:  # noqa: BLE001 - reported, not crashed
                self._write(conn, {"ok": False, "error": str(exc)})
                return
            self._write(conn, {"ok": True, "result": result})
        finally:
            try:
                conn.close()
            except OSError:
                pass

    # --------------------------------------------------------------- framing

    @staticmethod
    def _read(conn: socket.socket) -> Optional[dict]:
        chunks = []
        total = 0
        while True:
            try:
                chunk = conn.recv(4096)
            except (socket.timeout, OSError):
                return None
            if not chunk:
                return None
            total += len(chunk)
            if total > MAX_MESSAGE:
                return None
            chunks.append(chunk)
            if b"\n" in chunk:
                break
        line = b"".join(chunks).split(b"\n", 1)[0]
        try:
            message = json.loads(line.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None
        return message if isinstance(message, dict) else None

    @staticmethod
    def _write(conn: socket.socket, message: dict) -> None:
        try:
            conn.sendall(json.dumps(message).encode("utf-8") + b"\n")
        except OSError:
            pass


class ControlClient:
    """One call, one response, then the connection closes."""

    def __init__(self, directory: str):
        self.directory = directory
        self.path = os.path.join(directory, "control.sock")

    def call(self, command: str, **arguments) -> dict:
        if sys.platform == "win32":
            return _win_call(self.directory, command, arguments)
        token = read_token(self.directory)
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(30)
            sock.connect(self.path)
            _send(sock, {"token": token})
            hello = _recv(sock)
            if hello is None or not hello.get("ok"):
                raise IpcError("the control channel refused the connection")
            _send(sock, dict(command=command, **arguments))
            reply = _recv(sock)
        except socket.timeout:
            raise IpcError("the control channel timed out")
        except OSError as exc:
            raise IpcError("the control channel is not reachable: %s" % exc)
        finally:
            try:
                sock.close()
            except OSError:
                pass
        if reply is None:
            raise IpcError("the control channel closed without an answer")
        if not reply.get("ok"):
            raise IpcError(str(reply.get("error") or "refused"))
        return reply.get("result") or {}


def _send(sock: socket.socket, message: dict) -> None:
    sock.sendall(json.dumps(message).encode("utf-8") + b"\n")


def _recv(sock: socket.socket) -> Optional[dict]:
    chunks = []
    total = 0
    while True:
        chunk = sock.recv(4096)
        if not chunk:
            return None
        total += len(chunk)
        if total > MAX_MESSAGE:
            return None
        chunks.append(chunk)
        if b"\n" in chunk:
            break
    try:
        message = json.loads(b"".join(chunks).split(b"\n", 1)[0].decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    return message if isinstance(message, dict) else None


def _new_token() -> str:
    return os.urandom(TOKEN_BYTES).hex()


def mode_of(path: str) -> int:
    """The permission bits, for tests that assert the directory is private."""
    return stat.S_IMODE(os.stat(path).st_mode)

def _pipe_path(directory):
    digest = hashlib.sha256(os.path.abspath(directory).encode()).hexdigest()[:32]
    return r'\\.\pipe\Afterglow-' + digest


def _win_read(handle, seconds=5):
    import time, win32file, win32pipe
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        size=win32pipe.PeekNamedPipe(handle,0)[1]
        if size>MAX_MESSAGE:
            raise IpcError("Message too long")
        if size:
            result=json.loads(win32file.ReadFile(handle,MAX_MESSAGE)[1])
            if not isinstance(result,dict):
                raise IpcError("Invalid message")
            return result
        time.sleep(.02)
    raise IpcError("Named pipe timeout")


def _win_call(directory, command, arguments):
    import time, win32pipe, win32file as wf, pywintypes
    path = _pipe_path(directory)
    token = read_token(directory)
    deadline = time.monotonic() + 0.6
    handle = None
    last_exc = None
    while True:
        try:
            win32pipe.WaitNamedPipe(path, 500)
            handle = wf.CreateFile(
                path, wf.GENERIC_READ | wf.GENERIC_WRITE, 0, None,
                wf.OPEN_EXISTING, 0, None)
            break
        except pywintypes.error as exc:
            last_exc = exc
            if exc.winerror in (2, 231) and time.monotonic() < deadline:
                time.sleep(0.025)
                continue
            raise IpcError("the control channel is not reachable: %s" % exc)
        except OSError as exc:
            raise IpcError("the control channel is not reachable: %s" % exc)
    try:
        body = json.dumps(dict(arguments, command=command, token=token)).encode("utf-8")
        if len(body) > MAX_MESSAGE:
            raise IpcError("Message too long")
        wf.WriteFile(handle, body)
        response = _win_read(handle)
        try:
            wf.WriteFile(handle, b"{}")
        except (OSError, pywintypes.error):
            pass
        if not response.get("ok"):
            raise IpcError(str(response.get("error") or "refused"))
        return response.get("result") or {}
    except (OSError, pywintypes.error) as exc:
        raise IpcError("the control channel failed: %s" % exc)
    finally:
        try:
            wf.CloseHandle(handle)
        except (OSError, pywintypes.error):
            pass
