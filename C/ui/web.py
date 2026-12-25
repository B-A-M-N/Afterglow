"""Local host web console on 127.0.0.1 (thin HTTP middleware, route table and window launch).

Only this browser page can confirm a new share. Every API request requires a
per-session random token, a loopback Host header, and (for POST) a loopback
Origin. The socket control channel stays read-only for layout/status and may
only stop or pause; it can never start a cast.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ..companion import create_application, save as save_config, validate as validate_config
from ..ipc import default_directory
from ..lifecycle import Lifecycle, LifecycleError
from .host_service import HostService, _normalize_url, _safe
from .onboarding import POLICY_KEYS, validate_templates
from .uploads import MAX_UPLOAD_BYTES, UPLOAD_CHUNK

_FONTS_RE = re.compile(r"@font-face\s*\{[^}]*\}", re.I)
MAX_JSON_BODY = 64 * 1024
_validate_templates = validate_templates


def _library_for(args):
    """A source file argument chooses its parent library and initial file."""
    given = Path(args[0]).expanduser().resolve() if args else None
    if given is not None and given.is_file():
        return given.parent, given
    return (given or Path("~/Videos/Afterglow").expanduser()), None


def _write_clipboard(text: str) -> None:
    """Best-effort OS clipboard copy (the web page also uses the Clipboard API)."""
    if not text:
        return
    try:
        if os.name == "nt":
            code = (
                "import ctypes;u=ctypes.windll.user32;k=ctypes.windll.kernel32;"
                "s=%r.encode('utf-16-le')+b'\\0\\0';"
                "u.OpenClipboard(None);u.EmptyClipboard();"
                "h=k.GlobalAlloc(0x0042,len(s));p=k.GlobalLock(h);"
                "ctypes.memmove(p,s,len(s));k.GlobalUnlock(h);u.SetClipboardData(13,h);u.CloseClipboard()"
            ) % text
            subprocess.Popen([sys.executable, "-c", code],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        if sys.platform == "darwin":
            p = subprocess.Popen(["pbcopy"], stdin=subprocess.PIPE)
            p.communicate(text.encode("utf-8"), timeout=3)
            return
        for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]):
            if shutil.which(cmd[0]):
                p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                p.communicate(text.encode("utf-8"), timeout=3)
                return
    except Exception:
        # Browser Clipboard API remains available; clipboard failure is non-fatal.
        pass


def create_http_server(session):
    """Build the loopback HTTP server with token/Host/Origin middleware and route table."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "AfterglowHost"

        def version_string(self):
            return self.server_version

        def log_message(self, fmt, *args):
            # Never log request lines or query strings (filenames/links).
            pass

        def _host_ok(self):
            host = (self.headers.get("Host") or "").strip().lower()
            return host in (f"127.0.0.1:{session.port}", f"localhost:{session.port}")

        def _origin_ok(self):
            origin = self.headers.get("Origin")
            if not origin:
                return True
            try:
                u = urllib.parse.urlsplit(origin)
            except ValueError:
                return False
            return u.scheme == "http" and (u.netloc or "").lower() in (
                f"127.0.0.1:{session.port}", f"localhost:{session.port}")

        def _token_ok(self):
            supplied = self.headers.get("X-Afterglow-Token") or ""
            return hmac.compare_digest(supplied, session.token)

        def _send(self, code, body, content_type):
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            if code >= 400:
                # Reject before reading a large/unauthenticated body; close so
                # unread request bytes cannot desynchronize the next request.
                self.close_connection = True
            self.send_response(code)
            if code >= 400:
                self.send_header("Connection", "close")
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            if content_type.startswith("text/html"):
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                    "connect-src 'self'; font-src data:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _json(self, code, obj):
            self._send(code, json.dumps(obj), "application/json; charset=utf-8")

        def _read_json(self):
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > MAX_JSON_BODY:
                return None
            raw = self.rfile.read(length) if length else b"{}"
            try:
                value = json.loads(raw.decode("utf-8"))
                return value if isinstance(value, dict) else None
            except (ValueError, UnicodeDecodeError):
                return None

        def do_GET(self):
            if not self._host_ok():
                return self._json(403, {"ok": False, "error": "Forbidden host."})
            path = urllib.parse.urlsplit(self.path).path
            ui_dir = Path(__file__).resolve().parent
            if path in ("/", "/index.html"):
                return self._send(200, (ui_dir / "host.html").read_bytes(), "text/html; charset=utf-8")
            if path == "/styles.css":
                fonts = ""
                html_path = ui_dir.parents[1] / "Afterglow.html"
                try:
                    fonts = "\n".join(_FONTS_RE.findall(html_path.read_text(encoding="utf-8")))
                except OSError:
                    pass
                body = (fonts + "\n" + (ui_dir / "host.css").read_text(encoding="utf-8")).encode("utf-8")
                return self._send(200, body, "text/css; charset=utf-8")
            if path == "/app.js":
                return self._send(200, (ui_dir / "host.js").read_bytes(), "application/javascript; charset=utf-8")
            if path == "/favicon.ico":
                ico = ui_dir / "afterglow.ico"
                if ico.is_file():
                    return self._send(200, ico.read_bytes(), "image/x-icon")
                return self._send(204, b"", "image/x-icon")
            if path == "/api/state":
                if not self._token_ok():
                    return self._json(403, {"ok": False, "error": "Forbidden."})
                return self._json(200, session.state())
            if path == "/api/preflight":
                if not self._token_ok():
                    return self._json(403, {"ok": False, "error": "Forbidden."})
                from ..preflight import run_preflight
                return self._json(200, run_preflight(check_chromium=True))
            return self._json(404, {"ok": False, "error": "Not found."})

        def do_POST(self):
            if not self._host_ok() or not self._origin_ok() or not self._token_ok():
                try:
                    pending = int(self.headers.get("Content-Length") or 0)
                    if 0 < pending <= MAX_JSON_BODY:
                        old_timeout = self.connection.gettimeout()
                        try:
                            self.connection.settimeout(0.5)
                            self.rfile.read(pending)
                        finally:
                            self.connection.settimeout(old_timeout)
                except (ValueError, OSError):
                    pass
                return self._json(403, {"ok": False, "error": "Forbidden."})
            split = urllib.parse.urlsplit(self.path)
            path = split.path
            if path == "/api/upload":
                query = urllib.parse.parse_qs(split.query)
                filename = (query.get("filename") or [""])[0]
                try:
                    length = int(self.headers.get("Content-Length") or -1)
                except ValueError:
                    length = -1
                result = session.receive_upload(filename, self.rfile, length)
                return self._json(result.get("status", 200), result)
            body = self._read_json()
            if body is None:
                return self._json(400, {"ok": False, "error": "Invalid JSON body."})
            if path == "/api/state":
                return self._json(200, session.state())
            if path == "/api/geometry":
                session.set_layout_rects(body)
                return self._json(200, {"ok": True})
            if path == "/api/select":
                return self._json(200, session.select_index(body.get("index")))
            if path == "/api/refresh":
                return self._json(200, {"ok": True, "state": session.refresh_library()})
            if path == "/api/filter":
                return self._json(200, {"ok": True, "state": session.set_filter(str(body.get("filter") or ""))})
            if path == "/api/permission":
                return self._json(200, {"ok": True, "state": session.set_permission(body.get("value") is True)})
            if path == "/api/open":
                return self._json(200, session.open_url(str(body.get("url") or "")))
            if path == "/api/preview":
                return self._json(200, session.open_local())
            if path == "/api/start":
                return self._json(200, session.live(body.get("mode") == "browser"))
            if path == "/api/pause":
                return self._json(200, session.pause())
            if path == "/api/resume":
                return self._json(200, session.resume())
            if path == "/api/copy":
                return self._json(200, session.copy())
            if path == "/api/stop":
                return self._json(200, session.stop())
            if path == "/api/close":
                result = session.close()
                return self._json(200, result)
            if path == "/api/setup":
                result = session.apply_setup(body)
                return self._json(result.get("status", 200), result)
            return self._json(404, {"ok": False, "error": "Not found."})

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = True
        request_queue_size = 32
    return Server(("127.0.0.1", 0), Handler)


class HostSession(HostService):
    """Composition root binding HostService to HTTP transport, IPC and desktop window launch."""

    def __init__(self, config, library, directory=None, initial=None):
        # Late-bound lambdas look up module globals at call time so tests can patch
        # web.create_application, web.validate_config, web.save_config and web._write_clipboard.
        super().__init__(
            config, library, directory=directory, initial=initial,
            create_app=lambda p: create_application(p),
            validate_cfg=lambda c: validate_config(c),
            save_cfg=lambda p, c: save_config(p, c),
            write_clipboard=lambda t: _write_clipboard(t),
        )

    def start_servers(self):
        self.httpd = create_http_server(self)
        self.port = self.httpd.server_address[1]
        self._http_thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self._http_thread.start()
        self.start_ipc()
        self._write_session_file()

    def _write_session_file(self):
        path = self._session_file()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            payload = json.dumps({"url": f"http://127.0.0.1:{self.port}", "token": self.token}).encode("utf-8")
            os.write(fd, payload)
        finally:
            os.close(fd)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass

    def teardown(self):
        with self.lock:
            if getattr(self, "_torn_down", False):
                return
        if self.httpd is not None:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
        if self.app_proc is not None and self.app_proc.poll() is None:
            try:
                self.app_proc.terminate()
                self.app_proc.wait(timeout=5)
            except Exception:
                try:
                    self.app_proc.kill()
                except Exception:
                    pass
        super().teardown()

    def shutdown_and_wait(self, _reason: str = "", timeout: float = 4.5) -> None:
        """Bounded synchronous stop + route revocation for signals and Windows session end."""
        self.close()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not self.shutdown_done:
            time.sleep(0.05)
        self.teardown()

    def run(self, auto_open=None, lock=None):
        if auto_open is None:
            auto_open = os.environ.get("AFTERGLOW_NO_AUTO_OPEN") != "1"
        self.start_servers()
        print("Control directory", self.directory, flush=True)
        if auto_open:
            self.app_proc = _launch_console_window(self.url_with_token())

        if lock is not None:
            lock.install(self.shutdown_and_wait)
        close_deadline = None
        try:
            while True:
                time.sleep(0.2)
                with self.lock:
                    if self.shutdown_done:
                        break
                    if self.closing and self.stop_requested.is_set() and close_deadline is None:
                        # Bounded grace period so a stuck encoder close cannot hang exit forever.
                        close_deadline = time.monotonic() + 25
                    if close_deadline is not None and time.monotonic() >= close_deadline:
                        break
        except (KeyboardInterrupt, SystemExit):
            self.shutdown_and_wait("interrupt", timeout=20.0)
        finally:
            if lock is not None:
                lock.restore()
            self.teardown()
        return 0


def _find_app_browser():
    """Locate a Chromium/Chrome executable for --app mode without starting Playwright."""
    candidates = []
    if sys.platform == "win32":
        bases = [os.environ.get("LOCALAPPDATA", ""), os.environ.get("PROGRAMFILES", ""),
                 os.environ.get("PROGRAMFILES(X86)", "")]
        for base in bases:
            if base:
                candidates.append(Path(base) / "Google/Chrome/Application/chrome.exe")
                candidates.append(Path(base) / "Microsoft/Edge/Application/msedge.exe")
        pw_root = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "ms-playwright"
    elif sys.platform == "darwin":
        candidates.append(Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))
        pw_root = Path.home() / "Library/Caches/ms-playwright"
    else:
        for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
            found = shutil.which(name)
            if found:
                candidates.append(Path(found))
        pw_root = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache/ms-playwright")))

    for c in candidates:
        if c.is_file():
            return str(c)
    if pw_root.is_dir():
        patterns = ("chrome-linux*/chrome", "chrome-linux/chrome", "chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
                    "chrome-win*/chrome.exe")
        found = []
        for pat in patterns:
            found.extend(pw_root.glob("chromium-*/" + pat))
        if found:
            return str(sorted(found, reverse=True)[0])
    return None


def _launch_console_window(url):
    exe = _find_app_browser()
    profile_root = Path(os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache"))) / "afterglow-host-ui"
    if sys.platform == "win32":
        profile_root = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Afterglow" / "ui-profile"
    elif sys.platform == "darwin":
        profile_root = Path.home() / "Library/Caches/AfterglowHost"
    profile_root.mkdir(parents=True, exist_ok=True)
    if exe:
        try:
            return subprocess.Popen(
                [exe, "--app=" + url, "--window-size=1180,780", "--no-first-run",
                 "--no-default-browser-check", "--disable-infobars",
                 *(["--password-store=basic"] if sys.platform.startswith("linux") else []),
                 "--user-data-dir=" + str(profile_root)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass
    webbrowser.open(url, new=1)
    return None


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    library, initial = _library_for(args)
    library.mkdir(parents=True, exist_ok=True)

    directory = default_directory()
    os.makedirs(directory, mode=0o700, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass

    lock = Lifecycle(directory)
    try:
        lock.acquire()
    except LifecycleError as exc:
        print("Afterglow is already running (%s). Close that window first." % exc, file=sys.stderr)
        return 1
    session = None
    try:
        session = HostSession(
            os.environ.get("AFTERGLOW_CONFIG", "companion.json"),
            str(library), directory=directory, initial=str(initial) if initial else None)
        return session.run(lock=lock)
    except Exception as exc:
        print("Host console failed to start (" + type(exc).__name__ + ").", file=sys.stderr)
        return 1
    finally:
        if session is not None:
            session.teardown()
        lock.release()
