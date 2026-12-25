"""The host's wizard: what may be selected, and what each control does.

This is the logic behind the window. It is deliberately free of Tkinter so the
behaviour can be tested without a display, and so the window is a thin view over
decisions that already have a name.

The rules it enforces:

  * the library lists local files only, and only files the host approved;
  * selecting a title does not publish it;
  * going live requires a selected, isolated source and a ready program;
  * pausing gates the cast and keeps the link;
  * resuming returns to the same title on the same link;
  * emergency stop stops the cast and revokes the route;
  * if isolation is lost, the cast is gated and the viewer is shown the waiting
    card, which is silent, rather than whatever is on the display.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from ..program import MediaSource, Phase, ProgramError
from ..sources import IsolationError

VIDEO_EXTENSIONS = (".mp4", ".mkv", ".webm", ".mov", ".m4v")


class WizardError(Exception):
    """The wizard refused an action. The reason is safe to show."""


@dataclass(frozen=True)
class LibraryItem:
    path: str
    label: str
    size: int
    duration: float = 0.0


@dataclass
class WizardState:
    phase: str = "idle"
    selected: Optional[str] = None
    live: bool = False
    paused: bool = False
    published: bool = False
    isolation: str = "unknown"
    waiting: bool = False
    message: str = ""
    notes: List[str] = field(default_factory=list)


class Wizard:
    def __init__(self, program, library_dir: str,
                 capture=None,
                 probe: Optional[Callable[[str], float]] = None):
        self.program = program
        self.library_dir = os.path.abspath(library_dir)
        self.capture = capture
        self.probe = probe
        self._selected: Optional[str] = None
        from collections import deque
        self._notes = deque(maxlen=32)
        self.paused = None

    # ------------------------------------------------------------- library

    def library(self) -> List[LibraryItem]:
        """Local video files the host put in the library directory.

        Nothing is fetched, and nothing outside the directory is listed. A
        symlink that leaves the directory is not listed either.
        """
        items = []
        try:
            names = sorted(os.listdir(self.library_dir))
        except OSError:
            return items
        for name in names:
            path = os.path.join(self.library_dir, name)
            if not os.path.isfile(path):
                continue
            if not name.lower().endswith(VIDEO_EXTENSIONS):
                continue
            real = os.path.realpath(path)
            if not real.startswith(self.library_dir + os.sep):
                continue
            try:
                size = os.path.getsize(real)
            except OSError:
                continue
            duration = 0.0
            if self.probe is not None:
                try:
                    duration = self.probe(real)
                except Exception:  # noqa: BLE001 - a bad file is skipped, not fatal
                    duration = 0.0
            items.append(LibraryItem(real, name, size, duration))
        return items

    # ------------------------------------------------------------ selection

    def select(self, path: str) -> None:
        """Choose a title. This does not publish anything."""
        real = os.path.realpath(path)
        if not real.startswith(self.library_dir + os.sep):
            raise WizardError("that file is not in the library")
        if not os.path.isfile(real):
            raise WizardError("no such file in the library")
        if not real.lower().endswith(VIDEO_EXTENSIONS):
            raise WizardError("that is not a video file")
        self._selected = real
        self._notes.append("selected %s" % os.path.basename(real))

    @property
    def selected(self) -> Optional[str]:
        return self._selected

    def clear_selection(self) -> None:
        """Clear the local choice. A running cast is not affected."""
        self._selected = None

    def _source(self) -> MediaSource:
        if self._selected is None:
            raise WizardError("choose a title first")
        return MediaSource(self._selected, "file", True,
                           os.path.basename(self._selected))

    # -------------------------------------------------------------- control

    def go_live(self, source: Optional[MediaSource] = None) -> None:
        """Publish the selected title, or the isolated browser if asked."""
        self._require_isolation()
        target = source or self._source()
        try:
            if self.program.view()["phase"] == "idle":
                self.program.start()
            self.program.go_live(target)
            self.paused = None
            if hasattr(self.program,"watch"):
                self.program.watch()
        except ProgramError as exc:
            raise WizardError(str(exc))
        self._notes.append("live: %s" % target.label)

    def pause(self) -> None:
        """Gate the cast. The link stays where it is."""
        try:
            core = getattr(self.program, "program", self.program)
            current = getattr(core, "source", None)
            if current and current.kind == "browser":
                current.spec["guard"].pause()
            self.paused = current or self._source()
            if self.paused.kind == "file":
                self.paused.spec["offset"] = getattr(getattr(core,"encoder",None),"position",0)
            self.program.gate("paused by the host")
        except ProgramError as exc:
            raise WizardError(str(exc))
        self._notes.append("paused")

    def resume(self) -> None:
        """Return to the same title on the same link."""
        if self._selected is None:
            raise WizardError("choose a title first")
        if not self.paused or self.paused.kind != "file":
            raise WizardError("Choose Share video again in the browser")
        self.go_live(self.paused)

    def emergency_stop(self) -> None:
        """Stop and revoke. Nothing is left published."""
        report = self.program.stop()
        self._notes.append("stopped, route revoked=%s" % report.revoked_route)

    def start(self) -> None:
        try:
            self.program.start()
        except ProgramError as exc:
            raise WizardError(str(exc))

    # ------------------------------------------------------------ isolation

    def _require_isolation(self) -> None:
        if self.capture is None:
            return
        try:
            self.capture.check()
        except IsolationError as exc:
            self._notes.append("isolation lost: %s" % exc)
            raise WizardError(
                "the isolated display is not available, so nothing is cast")

    def isolation_ok(self) -> bool:
        if self.capture is None:
            return True
        try:
            self.capture.check()
            return True
        except IsolationError:
            return False

    # --------------------------------------------------------------- status

    def status(self) -> WizardState:
        view = self.program.view()
        phase = view.get("phase", "idle")
        isolated = self.isolation_ok()
        # Isolation lost while live is a gate, not a warning: the viewer must
        # not see whatever is on the display.
        waiting = not isolated and phase in ("live", "ready")
        if not isolated and phase == "live":
            self.program.gate("isolation lost")
            view = self.program.view()
            phase = view["phase"]
        return WizardState(
            phase=phase,
            selected=self._selected,
            live=phase == "live",
            paused=phase == "ready" and self.paused is not None,
            published=bool(view.get("published")),
            isolation="ok" if isolated else "lost",
            waiting=waiting,
            message="the waiting screen is showing" if waiting else "",
            notes=list(self._notes),
        )


def format_size(num_bytes: int) -> str:
    """A compact, human-readable byte size for the library detail line."""
    value = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return ("%d %s" % (int(value), unit)) if unit == "B" else ("%.1f %s" % (value, unit))
        value /= 1024
    return "0 B"


def next_step(phase: str, *, selected_name: Optional[str] = None,
              permission: bool = False, ready_browser: bool = False,
              source_mode: Optional[str] = None,
              paused_kind: Optional[str] = None, pending: bool = False,
              stopping: bool = False, copied: bool = False) -> str:
    """One short next-action sentence for the host window's guidance line.

    Pure and Tk-free so the wording for every program phase is unit-tested
    directly. URLs and raw paths never appear here.
    """
    name = (selected_name or "").strip()
    if len(name) > 46:
        name = name[:43] + "…"
    if stopping:
        return "Stopping the cast and revoking its viewer link…"
    if pending or phase == "starting":
        return "Checking the output with a real receiver. Viewers see a silent waiting card until it verifies."
    if phase == "live":
        if copied:
            return "Link copied. Paste it into VRChat → Media & Cast → Play in room."
        return "On air. Use Copy room link to share for Media & Cast → Play in room."
    if phase == "recovering":
        return "Output interrupted — reconnecting automatically. Viewers see the silent waiting card meanwhile."
    if phase == "ended":
        return "This session ended and its link was revoked. Choose Go live or Share video for a fresh link."
    if phase == "ready":
        if paused_kind == "file":
            return "Paused for viewers. Resume returns to the same spot on the same link."
        if paused_kind == "browser" or ready_browser:
            return "Paused for viewers. Play the video in Chromium (fullscreen for embedded players), confirm permission and press Share video."
        return "The silent waiting card is live. Confirm permission and choose a source to begin."
    if source_mode == "browser" or (ready_browser and not name):
        if ready_browser and permission:
            return "Browser open and permission confirmed. Start playback in Chromium (fullscreen if required), then press Share video."
        if ready_browser:
            return "Website open in Chromium. Start playback (fullscreen if required), then confirm sharing permission."
        return "Opening website in Chromium…"
    if name and permission:
        return "Ready to share %s. Choose Go live · file to start." % name
    if name:
        return "Selected %s. Tick the permission switch below to enable sharing." % name
    return "Pick a file on the left or open an HTTPS page on the right. Nothing plays in the room until you share."