"""The isolated browsing session.

What the lab helper did and this does not:

  * it tailed the newest VRChat log and acted on a tag any client could print;
  * it started on a third-party directory and carried a branded start page;
  * it had a "Directory" action that navigated straight to a provider index;
  * it adopted the newest tab after every click, so a popup could take over the
    shared screen;
  * it filtered a page's own links to suit one provider.

This starts on an offline page with Open URL, My Library and the operator's own
bookmarks. Navigation is by user action only. Every request, redirect and
subresource passes the destination policy, which runs here and not inside the
page. Service workers are blocked, because a worker can outlive the page and
keep talking to the network after the policy has been applied to the document.
"""
from __future__ import annotations

import base64
import errno
import ipaddress
import os
import select
import shutil
import socket
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from . import policy
from .browser_capture import _BEGIN, _FRAME_PROBE_JS, _REASONS, ElementCapture, _inspect_frames  # noqa: F401
from .browser_ext import _extension_dir, _extension_id, _extension_id_for_dir, _extra_extensions  # noqa: F401

_SAME_TAB_INIT_JS = r"""
document.addEventListener("click", (ev) => {
  if (!ev.isTrusted) return;
  const a = ev.target && ev.target.closest ? ev.target.closest("a[href]") : null;
  if (!a) return;
  const target = (a.getAttribute("target") || "").toLowerCase();
  if (target && target !== "_self" && target !== "_top" && target !== "_parent") {
    const href = a.href || "";
    if (href.startsWith("https://")) {
      a.setAttribute("target", "_self");
    }
  }
}, true);
"""

OFFLINE_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Afterglow</title>
<style>
 body{margin:0;background:#101522;color:#ffb790;font:28px/1.45 system-ui,sans-serif;
      display:flex;align-items:center;justify-content:center;height:100vh;text-align:center}
 main{max-width:820px;padding:0 32px}
 h1{font-size:44px;margin:0 0 18px}
 p{color:#cfd8e6;margin:10px 0}
 code{color:#ffb790}
</style></head>
<body><main>
 <h1>Afterglow</h1>
 <p>Nothing is open. Choose <b>Open URL</b> and type the address you want, or
    open <b>My Library</b> for the files and bookmarks you added yourself.</p>
 <p>Casting is a separate, deliberate action. Nothing is shared until you start it.</p>
</main></body></html>"""


@dataclass
class Choice:
    """One numbered item on the current page. Re-resolved before use."""
    index: int
    label: str
    href: str
    generation: int


@dataclass
class BrowserConfig:
    display: str = ""          # dedicated display, e.g. :99
    audio_sink: str = ""       # isolated sink name
    window: Tuple[int, int] = (1280, 720)
    allow_local: bool = False  # only the authorized library adapter sets this
    bookmarks: List[Tuple[str, str]] = field(default_factory=list)
    channel: str = ""          # optional Playwright channel override (e.g. "chrome", "msedge")
    extensions: Tuple[str, ...] = ()  # optional user-supplied unpacked extension directories


class Browser:
    """Owns one Chromium instance and one page.

    playwright is imported at start(), so this module can be imported and
    tested without it installed.
    """

    def __init__(self, config: BrowserConfig, session=None,
                 refuse: Optional[Callable[[str], None]] = None):
        self.config = config
        self.session = session
        self.refuse = refuse or (lambda reason: None)
        self._pw = None
        self._browser = None
        self._context = None
        self._page = None
        self._profile_dir: Optional[str] = None
        self._ext_id: str = ""
        self._allowed_ext_ids: set[str] = set()
        self._page_closed = False
        self._dns_lock = threading.Lock()
        self._dns_cache: Dict[Tuple[str, int], float] = {}
        self._popup_kills_capture: bool = True
        self._generation = 0
        self._choices: List[Choice] = []
        self._blocked = 0

    # --------------------------------------------------------------- start

    def start(self) -> None:
        from playwright.sync_api import sync_playwright  # local import on purpose
        self._pw = sync_playwright().start()
        args = [
            "--window-size=%d,%d" % self.config.window,
            "--window-position=0,0",
            "--disable-infobars",
            # No silent permission grants or background phoning home.
            "--disable-background-networking",
            "--disable-sync",
            "--disable-component-update",
            "--deny-permission-prompts",
            "--disable-features=MediaSessionService",
            "--autoplay-policy=no-user-gesture-required",
            # Keep local speakers completely silent (no echo in VRChat) while
            # preserving internal audio routing for both captureStream() and tabCapture.
            "--disable-audio-output",
        ]
        ext_paths: List[str] = []
        bundled = _extension_dir()
        if bundled.is_dir() and (bundled / "manifest.json").is_file():
            ext_paths.append(str(bundled))
            self._ext_id = _extension_id(bundled)
            if self._ext_id:
                self._allowed_ext_ids.add(self._ext_id)
                args.append("--allowlisted-extension-id=" + self._ext_id)
        for extra in _extra_extensions(self.config.extensions):
            extra_id = _extension_id_for_dir(Path(extra))
            if extra_id:
                self._allowed_ext_ids.add(extra_id)
            if extra not in ext_paths:
                ext_paths.append(extra)
        if ext_paths:
            joined = ",".join(ext_paths)
            args.append("--disable-extensions-except=" + joined)
            args.append("--load-extension=" + joined)

        self._profile_dir = tempfile.mkdtemp(prefix="afterglow-browser-")
        channel = self.config.channel or os.environ.get("AFTERGLOW_BROWSER_CHANNEL", "").strip() or "chromium"
        self._context = self._pw.chromium.launch_persistent_context(
            self._profile_dir,
            channel=channel,
            headless=False,
            chromium_sandbox=True,
            args=args,
            no_viewport=True,
            accept_downloads=False,
            permissions=[],
            service_workers="block",
            viewport=None,
        )
        self._browser = None
        self._context.add_init_script(_SAME_TAB_INIT_JS)
        self._context.route("**/*", self._on_request)
        self._page = self._context.pages[0] if self._context.pages else self._context.new_page()
        self._page_closed = False
        self._page.bring_to_front()
        self._context.on("page", self._on_page)
        self._page.on("framenavigated", self._on_navigated)
        self._page.on("close", self._on_main_page_close)
        self.show_offline()

    def _on_main_page_close(self, *_args) -> None:
        self._page_closed = True
        # Invalidate any active capture loop immediately.
        self._generation += 1

    def is_open(self) -> bool:
        """Non-blocking pure-Python check (safe to call from Tk's thread)."""
        return bool(
            self._context is not None
            and self._page is not None
            and not self._page_closed
        )

    def _service_worker(self, cdp=None):
        if self._context is None or not self._ext_id:
            return None
        prefix = "chrome-extension://%s/" % self._ext_id
        scope = "chrome-extension://%s/" % self._ext_id

        def find_worker():
            for w in reversed(list(self._context.service_workers)):
                if w.url.startswith(prefix):
                    return w
            return None

        own_cdp = None
        session = cdp
        try:
            if session is None and self._page is not None and not self._page.is_closed():
                own_cdp = session = self._context.new_cdp_session(self._page)

            def target_running():
                if session is None:
                    return find_worker() is not None
                infos = session.send("Target.getTargets").get("targetInfos", [])
                return any(
                    t.get("type") == "service_worker" and t.get("url", "").startswith(prefix)
                    for t in infos
                )

            worker = find_worker()
            if worker is not None and target_running():
                return worker

            # MV3 suspended or stopped the worker. Wake it via CDP before waiting.
            if session is not None:
                try:
                    session.send("ServiceWorker.enable")
                    session.send("ServiceWorker.startWorker", {"scopeURL": scope})
                except Exception:
                    pass
            try:
                worker = self._context.wait_for_event(
                    "serviceworker",
                    predicate=lambda w: w.url.startswith(prefix),
                    timeout=2000,
                )
                if worker is not None:
                    return worker
            except Exception:
                pass
            # Chromium can restart a stopped extension worker on the same target
            # id without emitting a fresh Playwright serviceworker event.
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                worker = find_worker()
                try:
                    running = target_running()
                except Exception:
                    running = True
                if worker is not None and running:
                    return worker
                if self._page is not None and not self._page.is_closed():
                    self._page.wait_for_timeout(50)
                else:
                    time.sleep(0.05)
            return None
        except Exception:
            return None
        finally:
            if own_cdp is not None:
                try:
                    own_cdp.detach()
                except Exception:
                    pass

    def show_offline(self) -> None:
        self._page.set_content(OFFLINE_PAGE)
        self._generation += 1
        self._choices = []

    # ------------------------------------------------------------- network

    def _dns_global_allowed(self, host: str, port: int) -> bool:
        """Verified global-IP DNS check with a bounded 30s TTL cache.

        Only positive global-IP verdicts are cached. Any non-global answer or
        resolver failure fails closed and is never cached.
        """
        key = (host, port)
        now = time.monotonic()
        with self._dns_lock:
            if self._dns_cache.get(key, 0.0) > now:
                return True
            self._dns_cache.pop(key, None)
        try:
            ips = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            ok = bool(ips) and all(ipaddress.ip_address(addr[4][0]).is_global for addr in ips)
        except (OSError, ValueError):
            return False
        if not ok:
            return False
        with self._dns_lock:
            if len(self._dns_cache) >= 1024:
                stale = [k for k, exp in self._dns_cache.items() if exp <= now]
                for k in stale:
                    self._dns_cache.pop(k, None)
                if len(self._dns_cache) >= 1024:
                    for k, _ in sorted(self._dns_cache.items(), key=lambda kv: kv[1])[:128]:
                        self._dns_cache.pop(k, None)
            self._dns_cache[key] = now + 30.0
        return True

    def _on_request(self, route, request):
        """Policy runs here, outside the page, for every hop."""
        url = request.url
        if url.startswith("chrome-extension://"):
            host = urlsplit(url).netloc.split(":", 1)[0].lower()
            allowed = set(self._allowed_ext_ids)
            if self._ext_id:
                allowed.add(self._ext_id)
            if host and host in allowed:
                route.continue_()
                return
        if request.resource_type == "document" and url.startswith(("about:", "data:")):
            route.continue_()
            return
        if url.startswith("blob:https://"):
            inner = url[len("blob:"):]
            if policy.classify(inner, allow_local=self.config.allow_local, allow_alt_port=True).ok:
                route.continue_()
                return
            self._blocked += 1
            route.abort("blockedbyclient")
            return
        allow_alt_port = request.resource_type != "document"
        verdict = policy.classify(
            url, allow_local=self.config.allow_local, allow_alt_port=allow_alt_port
        )
        if verdict.ok and verdict.host:
            port = urlsplit(url).port or 443
            if not self._dns_global_allowed(verdict.host, port):
                route.abort("blockedbyclient")
                return
        if not verdict.ok:
            self._blocked += 1
            self.refuse(verdict.reason)
            route.abort("blockedbyclient")
            return
        route.continue_()

    def _on_page(self, page) -> None:
        """An unrequested popup is closed, not adopted."""
        if page is self._page:
            return
        if self._popup_kills_capture:
            self._generation += 1
        try:
            page.close()
        except Exception:  # noqa: BLE001 - the page may already be gone
            pass

    def _on_navigated(self, frame) -> None:
        if frame is not self._page.main_frame:
            return
        # Any document change invalidates the numbered choices.
        self._generation += 1
        self._choices = []

    @property
    def blocked(self) -> int:
        return self._blocked

    # ------------------------------------------------------------ commands

    def open_url(self, url: str) -> None:
        policy.require(url, allow_local=self.config.allow_local)
        self._page.goto(url, wait_until="domcontentloaded")
        self._generation += 1
        self._choices = []

    def library(self) -> List[Tuple[str, str]]:
        return list(self.config.bookmarks)

    def open_bookmark(self, index: int) -> None:
        items = self.config.bookmarks
        if index < 0 or index >= len(items):
            raise policy.Refused("no such bookmark")
        self.open_url(items[index][1])

    # --------------------------------------------------- numbered navigation

    LINKS_JS = """() => {
      const seen = new Set(), rows = [];
      const walk = root => [...root.querySelectorAll('a[href]')]
        .flatMap(e => e.shadowRoot ? walk(e.shadowRoot) : [e]);
      for (const a of walk(document)) {
        if (!a.isConnected || a.closest('[aria-hidden="true"]')) continue;
        const r = a.getBoundingClientRect();
        if (r.width < 1 || r.height < 1) continue;
        const label = (a.getAttribute('aria-label') || a.innerText || a.title || '')
          .trim().split('\\n')[0].replace(/\\s+/g, ' ').slice(0, 82);
        const href = a.href || '';
        if (!label || seen.has(label) || !href.startsWith('https://')) continue;
        seen.add(label); rows.push({label, href});
        if (rows.length >= 8) break;
      }
      return rows;
    }"""

    def choices(self) -> List[Choice]:
        """Numbered navigation is an accessibility aid, not a provider index.

        It lists what the current document offers. It is invalidated by any
        navigation, so a choice can never act on a page that has changed.
        """
        rows = self._page.evaluate(self.LINKS_JS) or []
        self._choices = [Choice(i, r["label"], r["href"], self._generation)
                         for i, r in enumerate(rows[:8])]
        return self._choices

    def pick(self, index: int) -> None:
        """Re-resolve the element and prove it is still the one that was shown.

        A label is never turned into a URL. The element is re-queried, and if
        the document changed, the choice is refused.
        """
        if index < 0 or index >= len(self._choices):
            raise policy.Refused("no such choice")
        choice = self._choices[index]
        if choice.generation != self._generation:
            self._choices = []
            raise policy.Refused("the page changed. Refresh the list.")
        handle = self._page.evaluate_handle(
            """(href) => {
                 for (const a of document.querySelectorAll('a[href]'))
                   if (a.isConnected && a.href === href) return a;
                 return null;
               }""", choice.href).as_element()
        if handle is None:
            self._choices = []
            raise policy.Refused("the page changed. Refresh the list.")
        policy.require(choice.href, allow_local=self.config.allow_local)
        handle.click(timeout=6500)

    # --------------------------------------------------------------- media

    def media_state(self) -> Dict[str, object]:
        """Read-only facts about the visible video, for the gates."""
        for frame in self._page.frames:
            videos = frame.locator("video:visible")
            if not videos.count():
                continue
            return videos.first.evaluate(
                "v => ({paused: v.paused, ended: v.ended, muted: v.muted,"
                " ready: v.readyState, w: v.videoWidth,"
                " frames: v.getVideoPlaybackQuality().totalVideoFrames})")
        return {"present": False}

    def fullscreen(self) -> bool:
        return bool(self._page.evaluate("!!document.fullscreenElement"))

    def close(self) -> None:
        self._page_closed = True
        try:
            if self._context is not None:
                try:
                    self._context.close()
                except Exception:  # noqa: BLE001 - browser/window may already be closed
                    pass
                self._context = None
        finally:
            if self._browser is not None:
                try:
                    self._browser.close()
                except Exception:  # noqa: BLE001
                    pass
                self._browser = None
            if self._pw is not None:
                try:
                    self._pw.stop()
                except Exception:  # noqa: BLE001
                    pass
                self._pw = None
            if self._profile_dir:
                shutil.rmtree(self._profile_dir, ignore_errors=True)
                self._profile_dir = None

class PrivateWindow:
    """One thread owns Chromium. The only source is a specific HTML media element."""
    def __init__(self):
        from concurrent.futures import ThreadPoolExecutor
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.browser = None
        self.active = None
        self.problem = ""
        self._preview_is_file = False
        self._closed = False

    def open(self, url=None, file=None):
        self.cancel()
        return self.pool.submit(self._open, url, file).result(30)

    @staticmethod
    def _browser_alive(b) -> bool:
        try:
            return bool(b is not None and b.is_open())
        except Exception:
            return False

    def is_open(self) -> bool:
        """Non-blocking check for external/manual browser close detection."""
        return self._browser_alive(self.browser)

    def _open(self, url, file):
        from pathlib import Path
        existing = self.browser
        can_reuse = (
            file is None
            and existing is not None
            and not self._preview_is_file
            and self._browser_alive(existing)
        )
        if can_reuse:
            b = existing
        else:
            if existing is not None:
                existing.close()
            b = self.browser = Browser(BrowserConfig())
            b.start()
            self._preview_is_file = False
        if file:
            self._preview_is_file = True
            # A separate origin for an explicitly selected local library item.
            # Its synthetic document is never reachable from a remote page.
            import mimetypes
            p = Path(file)
            origin = "https://library.invalid/"
            def serve(route):
                if route.request.url == origin:
                    route.fulfill(content_type="text/html",body='<title>Private preview</title><body style="background:#101522;color:white">Private preview <video controls loop style="width:90%" src="/media"></video>')
                elif route.request.url == origin+"media":
                    import re
                    size = p.stat().st_size
                    request = route.request.headers.get("range","bytes=0-")
                    match = re.fullmatch(r"bytes=(\d+)-(\d*)",request)
                    if not match:
                        route.fulfill(status=416)
                        return
                    start = int(match[1])
                    end = min(size-1,start+4*1024*1024-1,int(match[2] or size))
                    if start>end:
                        route.fulfill(status=416)
                        return
                    with p.open("rb") as handle:
                        handle.seek(start)
                        data = handle.read(end-start+1)
                    route.fulfill(status=206,body=data,content_type=mimetypes.guess_type(p.name)[0] or "video/webm",
                                  headers={"Accept-Ranges":"bytes","Content-Range":f"bytes {start}-{end}/{size}"})
                else:
                    route.abort()
            b._page.route("**/*",serve)
            b._page.goto(origin,wait_until="domcontentloaded")
            b._page.wait_for_function("document.querySelector('video').readyState>=2",timeout=10000)
        else:
            b.open_url(url)
        self.problem = ""
        if not can_reuse:
            self.pool.submit(self._events, b)

    def _events(self, b):
        try:
            if b is self.browser and b._page is not None and not b._page.is_closed():
                b._page.wait_for_timeout(80)
                self.pool.submit(self._events, b)
        except Exception:  # noqa: BLE001 - target closed externally
            pass

    def capture(self):
        import threading
        if self.browser is None:
            raise ValueError("Open a private preview first")
        self.cancel()
        ready = threading.Event()
        guard = self.active = ElementCapture()
        self.pool.submit(self._record,guard,ready)
        if not ready.wait(8) or not guard.valid():
            guard.cancel()
            # The recorder sets the reason when the page refused. A generic
            # sentence here is what made every refusal look the same.
            raise ValueError(_REASONS.get(guard.reason,
                "A single playable, unprotected video with audio is required"))
        return guard

    def last_reason(self) -> str:
        """Human-readable reason the most recent capture stopped or was refused."""
        active = self.active
        if active is None or not getattr(active, "reason", ""):
            return ""
        return _REASONS.get(active.reason, "")

    def _record(self, guard, ready):
        import os, base64
        b = self.browser
        generation = b._generation
        cdp = None
        sw = None
        mode = ""
        try:
            cdp = b._context.new_cdp_session(b._page)
            fid = cdp.send("Page.getFrameTree")["frameTree"]["frame"]["id"]
            context = cdp.send("Page.createIsolatedWorld", {"frameId":fid,"worldName":"approved-media"})["executionContextId"]
            def js(code):
                result = cdp.send("Runtime.evaluate",{"contextId":context,"expression":code,
                                "returnByValue":True,"awaitPromise":True,"userGesture":True})
                if "exceptionDetails" in result:
                    raise ValueError("Browser declined capture")
                return result["result"].get("value")
            outcome = js(_BEGIN) or {}
            if outcome.get("ok"):
                mode = "dom"
                b._popup_kills_capture = True
            else:
                reason = outcome.get("reason") or "no_visible_video"
                if reason in ("drm_protected", "multiple_videos"):
                    guard.reason = reason
                    raise ValueError(_REASONS.get(reason, "No eligible video"))
                # Embedded iframe or cross-origin media: require fullscreen, non-DRM,
                # inspectable frames and a single active video, then capture only this tab.
                info = _inspect_frames(b._page)
                if info.get("uninspectable", 0) > 0:
                    guard.reason = "frame_uninspectable"
                    raise ValueError(_REASONS["frame_uninspectable"])
                if info["drm"]:
                    guard.reason = "drm_protected"
                    raise ValueError(_REASONS["drm_protected"])
                if info["playing"] > 1:
                    guard.reason = "multiple_videos"
                    raise ValueError(_REASONS["multiple_videos"])
                if info["eligible"] == 0:
                    guard.reason = "no_visible_video"
                    raise ValueError(_REASONS["no_visible_video"])
                if not info["fullscreen"]:
                    guard.reason = "fullscreen_required"
                    raise ValueError(_REASONS["fullscreen_required"])
                if info["playing"] != 1:
                    guard.reason = "not_playing"
                    raise ValueError(_REASONS["not_playing"])
                sw = b._service_worker(cdp=cdp)
                if sw is None:
                    guard.reason = "tab_capture_failed"
                    raise ValueError(_REASONS["tab_capture_failed"])
                started = sw.evaluate(
                    "opts => globalThis.agStartCapture(opts)",
                    {
                        "url": b._page.url,
                        "width": b.config.window[0],
                        "height": b.config.window[1],
                        "fps": 30,
                    },
                ) or {}
                if not started.get("ok"):
                    guard.reason = started.get("reason") or "tab_capture_failed"
                    raise ValueError(_REASONS.get(guard.reason, _REASONS["tab_capture_failed"]))
                mode = "tab"
                b._popup_kills_capture = False

            guard.beat = time.monotonic()
            ready.set()
            if not guard.connected.wait(3):
                return
            if hasattr(os, "set_blocking"):
                try:
                    os.set_blocking(guard.writer, False)
                except (AttributeError, OSError):
                    pass
            last = time.monotonic()
            last_gate_check = last
            uninspectable_streak = 0
            while guard.valid() and not self._closed and b._generation == generation:
                if mode == "dom":
                    chunk = js("readPacket()")
                    if chunk is None or time.monotonic() - last > 1.2:
                        break
                else:
                    now = time.monotonic()
                    if now - last_gate_check >= 0.25:
                        last_gate_check = now
                        info = _inspect_frames(b._page)
                        if info.get("uninspectable", 0) > 0:
                            uninspectable_streak += 1
                        else:
                            uninspectable_streak = 0
                        if (uninspectable_streak >= 2 or info["drm"]
                                or not info["fullscreen"] or info["playing"] != 1):
                            if info["playing"] > 1:
                                guard.reason = "multiple_videos"
                            elif uninspectable_streak >= 2:
                                guard.reason = "frame_uninspectable"
                            elif info["drm"]:
                                guard.reason = "drm_protected"
                            elif not info["fullscreen"]:
                                guard.reason = "fullscreen_required"
                            else:
                                guard.reason = "not_playing"
                            break
                    pkt = sw.evaluate("() => globalThis.agReadPacket()") or {}
                    if pkt.get("done") or time.monotonic() - last > 1.8:
                        if pkt.get("reason"):
                            guard.reason = pkt["reason"]
                        break
                    chunk = pkt.get("chunk", "")
                guard.beat = time.monotonic()
                if chunk:
                    last = guard.beat
                    data = base64.b64decode(chunk, validate=True)
                    if not self._write_chunk(guard, data):
                        break
                else:
                    b._page.wait_for_timeout(30)
        except Exception as exc:
            self.problem = type(exc).__name__
        finally:
            b._popup_kills_capture = True
            guard.cancel()
            ready.set()
            for fd in (guard.writer, guard.reader):
                try:
                    os.close(fd)
                except OSError:
                    pass
            if mode == "tab" and sw is not None and not self._closed:
                try:
                    sw.evaluate("() => globalThis.agStopCapture()")
                except Exception:
                    pass
            if cdp:
                try:
                    if mode == "dom" and not self._closed:
                        js("endPacket()")
                    cdp.detach()
                except Exception:
                    pass

    def _write_chunk(self, guard, data) -> bool:
        """Bounded, non-blocking pipe write that never outlives guard.cancel().

        Windows pipes cannot be polled with select(); a blocking os.write on a
        full pipe whose reader (Decoder/ffmpeg) is closing would wedge the
        single pool thread and hang PrivateWindow.close() past its 10s timeout.
        """
        view = memoryview(data)
        chunk_size = 4096 if os.name == "nt" else 65536
        last_progress = time.monotonic()
        while view and guard.valid() and not self._closed:
            try:
                if os.name != "nt" and not select.select([], [guard.writer], [], .05)[1]:
                    if time.monotonic() - last_progress > 1.5:
                        return False
                    continue
                written = os.write(guard.writer, view[:chunk_size])
            except OSError as exc:
                if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EINTR) or isinstance(exc, InterruptedError):
                    guard.done.wait(0.05)
                    if time.monotonic() - last_progress > 1.5:
                        return False
                    continue
                return False
            if written <= 0:
                return False
            view = view[written:]
            last_progress = time.monotonic()
            guard.beat = last_progress
        return not view

    def cancel(self):
        if self.active:
            self.active.cancel()

    def close(self):
        self._closed = True
        self.cancel()
        def cleanup():
            b,self.browser = self.browser,None
            self._preview_is_file = False
            if b:
                b.close()
        try:
            self.pool.submit(cleanup).result(10)
        finally:
            self.pool.shutdown(wait=False, cancel_futures=True)
