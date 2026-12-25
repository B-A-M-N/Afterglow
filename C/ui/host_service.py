"""Pure UI-agnostic host session controller (state machine, wizard, browser window, jobs).

No HTTP server, no BaseHTTPRequestHandler, no subprocess or OS window launching. Application
and clipboard factories are injected so callers (and tests) control external side effects.
"""
from __future__ import annotations

import collections
import os
import secrets
import shutil
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..ipc import ControlServer
from ..program import MediaSource, ProgramError
from .. import policy
from ..browser import PrivateWindow
from ..companion import create_application, save as save_config, validate as validate_config
from .controller import Wizard, WizardError, format_size, next_step
from .onboarding import apply_web_setup, _safe
from .uploads import stage_upload


def _normalize_url(raw: str) -> str:
    """Turn a bare public domain into an HTTPS address without touching explicit schemes."""
    text = (raw or "").strip()
    if not text or "://" in text or text.startswith(("about:", "data:", "file:")):
        return text
    return "https://" + text


class HostService:
    """UI-agnostic host session state and actions shared by HTTP and ControlServer."""

    def __init__(self, config, library, directory=None, initial=None, create_app=None,
                 validate_cfg=None, save_cfg=None, write_clipboard=None):
        self.config = str(config)
        self.library = str(Path(library).expanduser().resolve())
        Path(self.library).mkdir(parents=True, exist_ok=True)
        self.initial = str(initial) if initial else None
        self._owns_directory = directory is None
        self.directory = directory or tempfile.mkdtemp(prefix="afterglow-web-")
        os.makedirs(self.directory, mode=0o700, exist_ok=True)

        self.lock = threading.RLock()
        self.work = ThreadPoolExecutor(max_workers=1)
        self.window = PrivateWindow()
        self.pending = False
        self.closing = False
        self.stop_requested = threading.Event()
        self.stop_finished = False
        self.shutdown_done = False
        self.wizard = None
        self.controller = None
        self.link = None
        self.link_copied = False
        self.message = "Ready. Nothing is playing in the room yet."
        self.source_mode = None  # "file", "browser", or None
        self.ready_browser = False
        self.browser_state = "idle"  # idle, opening, open, starting, live, failed
        self.browser_error = ""
        self.files = []
        self.shown = []
        self.filter_text = ""
        self.permission = False
        self.needs_setup = False
        self.setup_error = ""
        self._last_phase = None
        self._results = collections.deque()
        self._live_source = ""
        self._layout_snapshot = {
            "width": 1180, "height": 780, "permission": False,
            "widgets": {name: {"x": 10, "y": 10 + 60 * i, "w": 180, "h": 44, "state": "normal"}
                        for i, name in enumerate(("list", "perm", "go_live", "share", "pause",
                                                  "resume", "copy", "stop", "preview", "open"))},
        }
        self._stop_monitor = threading.Event()
        self._monitor = None
        self.server = None
        self.httpd = None
        self.app_proc = None
        self.token = secrets.token_hex(32)
        self.port = 0
        self._create_app = create_app or create_application
        self._validate_cfg = validate_cfg or validate_config
        self._save_cfg = save_cfg or save_config
        self._write_clipboard = write_clipboard or (lambda text: None)
        self._new(preferred=self.initial)

    def _new(self, preferred=None):
        with self.lock:
            chosen = preferred
            try:
                self.controller = self._create_app(self.config)
                self.wizard = Wizard(self.controller, self.library)
                self.needs_setup = False
                self.setup_error = ""
            except Exception as exc:
                self.controller = None
                self.wizard = Wizard(None, self.library)
                self.needs_setup = True
                self.setup_error = "" if isinstance(exc, FileNotFoundError) else _safe(exc)
            self.link = None
            self.link_copied = False
            self.source_mode = None
            self.ready_browser = False
            self.browser_state = "idle"
            self.browser_error = ""
            self.permission = False
            self._last_phase = None
            initial_path = self.initial if preferred is None and self.initial is not None else preferred
            self._fill_library(preferred=initial_path, autoselect=True)
            if self.wizard is not None and self.wizard.selected is not None:
                self.source_mode = "file"
            self.message = ("Connect your relay once to enable sharing."
                            if self.needs_setup else "Ready. Nothing is playing in the room yet.")

    def tick(self):
        with self.lock:
            while self._results:
                msg = self._results.popleft()
                if isinstance(msg, tuple) and msg[0] == "__done__":
                    self.stop_finished = True
                    continue
                self.pending = False
                if isinstance(msg, tuple):
                    result = msg[0]
                    chosen = self.wizard.selected if self.wizard else None
                    if self.closing:
                        self.message = result
                        self.stop_finished = True
                        self.shutdown_done = True
                        return
                    try:
                        self._new(preferred=chosen)
                        self.stop_requested.clear()
                        self.message = result
                    except Exception:
                        self.message = "Stopped. Reopen the host console to start a new session."
                    continue
                self.message = msg
            if self.needs_setup or self.controller is None:
                if self.closing and not self.pending:
                    self.shutdown_done = True
                return

            state = self.controller.view()
            phase = state["phase"]
            if phase != self._last_phase:
                prev_phase = self._last_phase
                self._last_phase = phase
                if phase == "ready" and prev_phase == "live" and not self.stop_requested.is_set():
                    drop_reason = self.window.last_reason() if hasattr(self.window, "last_reason") else ""
                    if drop_reason:
                        self.message = drop_reason
                        self.browser_error = drop_reason
                    if self.source_mode == "browser":
                        self.browser_state = "open" if self.ready_browser else "idle"
                if phase in ("recovering", "ended") and not self.stop_requested.is_set():
                    notes = self.controller.status().notes
                    note = _safe(notes[-1]) if notes else "the output stopped"
                    if phase == "recovering":
                        self.message = "Cast interrupted: " + note + " Reconnecting…"
                    else:
                        self.message = "Cast ended: " + note + " Pick a video and press Go live to start fresh."
                if phase == "ended":
                    self._clear_dead_link()
                    if self.browser_state == "live":
                        self.browser_state = "open" if self.ready_browser else "idle"

            if self.ready_browser and not self.window.is_open():
                self.ready_browser = False
                self.browser_state = "idle"
                if self.source_mode == "browser":
                    self.permission = False
            self._live_source = state.get("source") or ""
            self._layout_snapshot["permission"] = bool(self.permission)
            if self.app_proc is not None and not self.closing:
                try:
                    code = self.app_proc.poll()
                except Exception:
                    code = None
                if code is not None:
                    # Closing the dedicated app window stops and revokes the cast.
                    self.app_proc = None
                    self.close()
            if self.closing and not self.pending and (self.stop_finished or self.stop_requested.is_set()):
                self.shutdown_done = True

    def _fill_library(self, preferred=None, autoselect=True):
        term = (self.filter_text or "").strip().lower()
        self.files = self.wizard.library() if self.wizard is not None else []
        self.shown = [item for item in self.files if not term or term in item.label.lower()]
        target = None
        for i, item in enumerate(self.shown):
            if preferred and item.path == preferred:
                target = i
                break
        if target is None and autoselect and self.shown:
            target = 0
        if target is not None:
            self.wizard.select(self.shown[target].path)
            if self.source_mode is None:
                self.source_mode = "file"
        else:
            self.wizard.clear_selection()
            if self.source_mode == "file":
                self.source_mode = None
                self.permission = False

    def set_filter(self, term: str):
        with self.lock:
            self.filter_text = term or ""
            self._fill_library(preferred=self.wizard.selected if self.wizard else None, autoselect=False)
            return self.state()

    def refresh_library(self):
        with self.lock:
            if self.pending or self.stop_requested.is_set():
                return self.state()
            chosen = self.wizard.selected if self.wizard else None
            self._fill_library(preferred=chosen, autoselect=False)
            return self.state()

    def select_path(self, path: str):
        with self.lock:
            if self.pending or self.stop_requested.is_set() or self.closing:
                return {"ok": False, "error": "Busy."}
            try:
                changed = (path != self.wizard.selected) or (self.source_mode != "file")
                if path != self.wizard.selected:
                    self.wizard.select(path)
                self.source_mode = "file"
                if changed:
                    self.permission = False
                    self.ready_browser = False
                    if self.browser_state != "live":
                        self.browser_state = "idle"
                        self.browser_error = ""
            except (WizardError, ProgramError) as exc:
                return {"ok": False, "error": _safe(exc)}
            return {"ok": True, "state": self.state()}

    def select_index(self, index: int):
        with self.lock:
            if not isinstance(index, int) or index < 0 or index >= len(self.shown):
                return {"ok": False, "error": "Selection is not in the list."}
            return self.select_path(self.shown[index].path)

    def _source_ready_locked(self) -> bool:
        chosen = self.wizard.selected if self.wizard else None
        if self.source_mode == "file":
            return chosen is not None
        if self.source_mode == "browser":
            return bool(self.ready_browser)
        return False

    def set_permission(self, value: bool):
        with self.lock:
            want = bool(value)
            if want and not self._source_ready_locked():
                self.permission = False
                self.message = "Choose a source first."
                return self.state()
            self.permission = want
            return self.state()

    def submit(self, fn, message):
        with self.lock:
            if self.pending or self.closing or self.stop_requested.is_set():
                return False
            self.pending = True
            self.message = "Working…"

            def run():
                try:
                    fn()
                    self._results.append(message)
                except (WizardError, ProgramError, ValueError, policy.Refused) as exc:
                    self._results.append(_safe(exc))
                except Exception as exc:
                    self._results.append("Action failed (" + type(exc).__name__ + "). Check the selection, browser and relay.")
            self.work.submit(run)
            return True

    def open_url(self, raw_url):
        with self.lock:
            if self.closing:
                return {"ok": False, "error": "Host console is closing."}
            if self.pending or self.stop_requested.is_set():
                return {"ok": False, "error": "Still working on the last action."}
            url = _normalize_url(raw_url or "")
            if not url:
                self.message = "Paste a website address first."
                return {"ok": False, "error": self.message}
            try:
                policy.require(url, allow_local=False)
            except policy.Refused as exc:
                self.message = _safe(exc)
                return {"ok": False, "error": self.message}
            self.source_mode = "browser"
            self.permission = False
            self.ready_browser = False
            self.browser_state = "opening"
            self.browser_error = ""

            def prepare():
                try:
                    if self.controller is not None and self.controller.view()["phase"] == "live":
                        self.controller.gate("private browsing")
                    self.window.open(url, None)
                    with self.lock:
                        self.ready_browser = True
                        self.browser_state = "open"
                        self.browser_error = ""
                except Exception as exc:
                    with self.lock:
                        self.ready_browser = False
                        self.browser_state = "failed"
                        self.browser_error = _safe(exc)
                    raise
            if not self.submit(prepare, "Website opened. Start the video in Chromium."):
                return {"ok": False, "error": "Still working on the last action."}
            return {"ok": True}

    def open_local(self):
        with self.lock:
            if self.closing:
                return {"ok": False, "error": "Host console is closing."}
            if self.pending or self.stop_requested.is_set():
                return {"ok": False, "error": "Still working on the last action."}
            if not (self.wizard and self.wizard.selected):
                self.message = "Choose a video file first."
                return {"ok": False, "error": self.message}
            self.source_mode = "browser"
            self.permission = False
            self.ready_browser = False
            self.browser_state = "opening"
            self.browser_error = ""
            path = self.wizard.selected

            def prepare():
                try:
                    if self.controller is not None and self.controller.view()["phase"] == "live":
                        self.controller.gate("private browsing")
                    self.window.open(None, path)
                    with self.lock:
                        self.ready_browser = True
                        self.browser_state = "open"
                        self.browser_error = ""
                except Exception as exc:
                    with self.lock:
                        self.ready_browser = False
                        self.browser_state = "failed"
                        self.browser_error = _safe(exc)
                    raise
            if not self.submit(prepare, "Private browser preview is open (off-air)."):
                return {"ok": False, "error": "Still working on the last action."}
            return {"ok": True}

    def _restart(self):
        chosen = self.wizard.selected if self.wizard is not None else None
        try:
            close = getattr(self.controller, "close", None)
            if close is not None:
                close()
        except Exception:
            pass
        self._new(preferred=chosen)

    def live(self, browser: bool):
        with self.lock:
            if self.needs_setup or self.controller is None:
                return {"ok": False, "error": "Connect your relay first."}
            if self.pending or self.closing or self.stop_requested.is_set():
                return {"ok": False, "error": "Still working on the last action."}
            if not self.permission:
                self.message = "Confirm sharing permission for this title first."
                return {"ok": False, "error": self.message}
            if browser:
                if self.source_mode != "browser" or not self.ready_browser:
                    self.message = "Open a website or preview in Chromium first."
                    return {"ok": False, "error": self.message}
                self.browser_state = "starting"
                self.browser_error = ""
            else:
                if self.source_mode != "file" or not (self.wizard and self.wizard.selected):
                    self.message = "Select a local video file first."
                    return {"ok": False, "error": self.message}
            if self.controller.view()["phase"] == "ended":
                saved_mode = self.source_mode
                saved_ready = self.ready_browser
                saved_bstate = self.browser_state
                self._restart()
                if browser:
                    self.source_mode = saved_mode
                    self.ready_browser = saved_ready
                    self.browser_state = saved_bstate
            self.permission = False

            def start():
                try:
                    if self.controller.view()["phase"] == "idle":
                        self.controller.start()
                    elif self.controller.view()["phase"] == "live":
                        self.controller.gate("switch")
                    if self.stop_requested.is_set():
                        return
                    self.controller.watch()
                    guard = self.window.capture() if browser else None
                    try:
                        target = MediaSource("element", "browser", True, "Selected video", {"guard": guard}) if guard else None
                        self.wizard.go_live(target)
                    except Exception:
                        if guard:
                            guard.cancel()
                        raise
                    if browser:
                        with self.lock:
                            self.browser_state = "live"
                            self.browser_error = ""
                except Exception as exc:
                    if browser:
                        with self.lock:
                            self.browser_state = "failed"
                            self.browser_error = _safe(exc)
                    raise
            if not self.submit(start, "Stream is ready for your room. Copy room link and paste into Media & Cast → Play in room."):
                return {"ok": False, "error": "Still working on the last action."}
            return {"ok": True}

    def pause(self):
        with self.lock:
            if self.controller is not None and self.controller.view()["phase"] == "live":
                self.submit(self.wizard.pause, "Paused for viewers. The silent waiting card is showing on the same link.")
            return {"ok": True}

    def resume(self):
        with self.lock:
            if self.controller is None or self.wizard is None:
                return {"ok": False, "error": "Nothing to resume."}
            if self.wizard.paused and self.wizard.paused.kind == "file" and self.wizard.paused.source_id == self.wizard.selected:
                self.submit(self.wizard.resume, "File resumed on the same link.")
            else:
                self.message = "Select the same video in Chromium and confirm sharing again."
                return {"ok": False, "error": self.message}
            return {"ok": True}

    def copy(self):
        with self.lock:
            try:
                session = self.controller.program.route.session
            except Exception:
                session = None
            if self.controller is not None and session and self.controller.view()["phase"] in ("live", "ready"):
                self.link = session.view_url
                self.link_copied = True
                self.message = "Room link copied. Paste into VRChat → Media & Cast → Play in room."
                self._write_clipboard(self.link)
                return {"ok": True, "link": self.link}
            return {"ok": False, "error": "Go live first to get a viewer link."}

    def _clear_dead_link(self):
        if self.link:
            self.link = None
        self.link_copied = False

    def stop(self):
        with self.lock:
            if self.stop_requested.is_set():
                return {"ok": True, "accepted": True}
            self.stop_requested.set()
            self.permission = False
            self.ready_browser = False
            self.window.cancel()
            if self.controller is not None:
                self.controller.program.cancel.set()
            self._clear_dead_link()

            def cleanup():
                result = "Shutdown incomplete"
                try:
                    if self.controller is not None:
                        report = self.controller.close()
                        result = "Stopped and revoked" if report.revoked_route else "Stopped. No confirmed revocation."
                    else:
                        result = "Stopped."
                except Exception:
                    result = "Stopped. Close reported an error; the link is no longer served."
                finally:
                    self._results.append((result,))
                    self._results.append(("__done__",))
            self.work.submit(cleanup)
            return {"ok": True, "accepted": True}

    def close(self):
        with self.lock:
            self.closing = True
            if self.needs_setup or self.controller is None:
                self.stop_requested.set()
                self.shutdown_done = True
                return {"ok": True}
            return self.stop()

    def apply_setup(self, body: dict):
        ok, result = apply_web_setup(self.config, body, self._validate_cfg, self._save_cfg)
        if not ok:
            return result
        with self.lock:
            self._new(preferred=self.wizard.selected if self.wizard else None)
            if self.needs_setup:
                return {"ok": False, "status": 400, "error": self.setup_error or "Saved, but could not start."}
        return {"ok": True, "state": self.state()}

    def receive_upload(self, filename: str, stream, length: int):
        result = stage_upload(self.library, filename, stream, length)
        if not result.get("ok"):
            return result
        with self.lock:
            self.refresh_library()
            self.select_path(result["path"])
        return {"ok": True, "name": result["name"]}

    def set_layout_rects(self, data: dict):
        if not isinstance(data, dict):
            return
        widgets = data.get("widgets")
        if isinstance(widgets, dict):
            with self.lock:
                self._layout_snapshot["width"] = max(0, int(data.get("width") or 0))
                self._layout_snapshot["height"] = max(0, int(data.get("height") or 0))
                self._layout_snapshot["widgets"] = widgets
                self._layout_snapshot["permission"] = bool(self.permission)

    def _badge(self, phase):
        if self.stop_requested.is_set():
            return ("Stopping…", "warn")
        if self.pending or phase == "starting":
            return ("Starting…", "warn")
        if phase == "live":
            return ("Live · " + (self._live_source or "room"), "live")
        if phase == "ready":
            return ("Waiting card · silent", "warn")
        if phase == "recovering":
            return ("Reconnecting…", "warn")
        if phase == "ended":
            return ("Session ended", "err")
        return ("Private · off air", "idle")

    def state(self):
        with self.lock:
            if self.controller is None:
                phase = "idle"
                has_link = False
                published = False
                live_url = ""
            else:
                try:
                    view = self.controller.view()
                    phase = view["phase"]
                    published = bool(view.get("published"))
                except Exception:
                    phase = "idle"
                    published = False
                try:
                    sess = getattr(self.controller.program.route, "session", None)
                    live_url = getattr(sess, "view_url", "") if (phase in ("ready", "live") and sess is not None) else ""
                    has_link = bool(live_url)
                except Exception:
                    live_url = ""
                    has_link = False
            busy = self.pending or self.stop_requested.is_set()
            chosen = self.wizard.selected if self.wizard else None
            paused_kind = getattr(getattr(self.wizard, "paused", None), "kind", None)
            permitted = bool(self.permission)
            ready_browser = bool(self.ready_browser)
            source_mode = self.source_mode
            source_ready = self._source_ready_locked()

            enabled = {
                "open": not busy and not self.needs_setup,
                "preview": not busy and chosen is not None and not self.needs_setup,
                "go_live": (
                    not busy and source_mode == "file" and chosen is not None
                    and permitted and not self.needs_setup
                ),
                "share": (
                    not busy and source_mode == "browser" and ready_browser
                    and permitted and not self.needs_setup
                ),
                "pause": not busy and phase == "live",
                "resume": not busy and phase == "ready" and paused_kind == "file" and chosen is not None,
                "copy": not busy and phase in ("ready", "live") and has_link,
                "stop": not self.stop_requested.is_set() and not self.needs_setup and (phase != "idle" or self.pending),
                "perm": not busy and source_ready and not self.needs_setup,
                "list": not busy,
            }
            selected_item = next((i for i in self.files if i.path == chosen), None)
            if source_mode == "browser":
                source_label = self._live_source or ("Chromium website" if ready_browser else "")
            elif source_mode == "file":
                source_label = self._live_source or (selected_item.label if selected_item else "")
            else:
                source_label = self._live_source or ""
            hint = next_step(
                phase,
                selected_name=(selected_item.label if (selected_item and source_mode == "file") else None),
                permission=permitted,
                ready_browser=ready_browser,
                source_mode=source_mode,
                paused_kind=("file" if paused_kind == "file" else ("browser" if paused_kind == "browser" else None)),
                pending=self.pending,
                stopping=self.stop_requested.is_set(),
                copied=bool(self.link_copied),
            )
            if self.needs_setup:
                hint = "Connect your relay below — it takes one minute and never puts passwords in files."
            badge_text, badge_kind = self._badge(phase)
            if len(badge_text) > 42:
                badge_text = badge_text[:39] + "…"
            return {
                "ok": True,
                "phase": phase,
                "published": published,
                "busy": self.pending,
                "stopping": self.stop_requested.is_set(),
                "closing": self.closing,
                "needs_setup": self.needs_setup,
                "setup_error": self.setup_error,
                "source_mode": source_mode,
                "source_ready": source_ready,
                "ready_browser": ready_browser,
                "browser_state": self.browser_state,
                "browser_error": self.browser_error,
                "permission": permitted,
                "link": self.link or (live_url if has_link else None),
                "link_copied": bool(self.link_copied),
                "has_link": has_link,
                "badge": badge_text,
                "badge_kind": badge_kind,
                "message": _safe(self.message),
                "hint": hint,
                "selected": chosen,
                "selected_label": selected_item.label if selected_item else None,
                "selected_size": format_size(selected_item.size) if selected_item else "",
                "source_label": source_label,
                "paused_kind": paused_kind,
                "enabled": enabled,
                "library": [
                    {"label": item.label, "size": format_size(item.size),
                     "selected": item.path == chosen}
                    for item in self.shown
                ],
                "filter": self.filter_text,
                "library_path": self.library,
            }

    def dispatch(self, command, request):
        if command == "status":
            if self.controller is None:
                return {
                    "phase": "idle", "published": False, "busy": self.pending,
                    "stopping": self.stop_requested.is_set(), "recovered": 0,
                    "ready_browser": self.ready_browser,
                }
            core = self.controller.program
            return dict(phase=core.phase.value, published=core.view()["published"],
                        busy=self.pending, stopping=self.stop_requested.is_set(),
                        recovered=self.controller.status().recovered, ready_browser=self.ready_browser)
        if command == "layout":
            with self.lock:
                snap = dict(self._layout_snapshot)
                snap["permission"] = bool(self.permission)
                snap["widgets"] = dict(self._layout_snapshot["widgets"])
                return snap
        if command not in ("stop", "pause"):
            raise ValueError("Use the host window to confirm a new selection")
        if command == "stop":
            self.stop()
        else:
            self.pause()
        return {"accepted": True}

    def _session_file(self):
        return os.path.join(self.directory, "web-session.json")


    def start_ipc(self):
        self.server = ControlServer(self.directory, self.dispatch)
        self.server.start()
        self._monitor = threading.Thread(target=self._monitor_loop, daemon=True)
        self._monitor.start()


    def _monitor_loop(self):
        while not self._stop_monitor.is_set():
            try:
                self.tick()
            except Exception:
                pass
            self._stop_monitor.wait(0.1)

    def url_with_token(self):
        return f"http://127.0.0.1:{self.port}/#t={self.token}"

    def teardown(self):
        with self.lock:
            if getattr(self, "_torn_down", False):
                return
            self._torn_down = True
            self.closing = True
            self.shutdown_done = True
            if self.controller is not None:
                try:
                    self.controller.program.cancel.set()
                except Exception:
                    pass
        try:
            self.window.cancel()
        except Exception:
            pass
        try:
            self.window.close()
        except Exception:
            pass
        if self.server is not None:
            try:
                self.server.stop()
            except Exception:
                pass
        self._stop_monitor.set()
        if self._monitor is not None and self._monitor.is_alive():
            self._monitor.join(timeout=3)
        if self.controller is not None:
            try:
                self.controller.close()
            except Exception:
                pass
        self.work.shutdown(wait=True, cancel_futures=True)
        try:
            os.unlink(self._session_file())
        except OSError:
            pass
        if self._owns_directory:
            shutil.rmtree(self.directory, ignore_errors=True)
