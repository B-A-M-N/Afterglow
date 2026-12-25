"""The program output, separate from browsing.

The encoder gets a continuous video and audio feed. It starts on a locally
generated waiting card with silence. The browser preview never feeds the relay
directly, and the room never receives a window grab of whatever is on screen.

Ready means the publisher is running and an independent probe decoded
advancing frames and audio. A process that is alive, or an HTTP 200, is not
readiness. Local preview and publishing are separate facts: `preview` says the
encoder is attached, `published` says the relay is carrying it.

The transitions below are the whole contract. Each one is enforced here rather
than left to whichever button happened to be pressed.
"""
from __future__ import annotations

import time
import threading
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Optional


class Phase(str, Enum):
    IDLE = "idle"
    STARTING = "starting"
    READY = "ready"
    LIVE = "live"
    RECOVERING = "recovering"
    ENDED = "ended"


class ProgramError(Exception):
    """A transition the program will not make."""


@dataclass(frozen=True)
class MediaSource:
    """A bound media source. Only one of these may be live at a time."""
    source_id: str
    kind: str                       # "file", "browser" or "direct"
    isolated: bool                  # capture path keeps unrelated content out
    label: str = ""
    # For a browser source: the dedicated display and sink. Never a URL.
    spec: dict = field(default_factory=dict)


@dataclass
class StopReport:
    published: bool = False
    stopped_children: bool = False
    stopped_publisher: bool = False
    released_sink: bool = False
    released_display: bool = False
    revoked_route: bool = False
    cleared_session: bool = False
    notes: list = field(default_factory=list)


class Program:
    """Owns the encoder, the gates and the route lifetime.

    encoder  an object with open_media_pipe() -> read descriptor, start_card(),
             attach(source), detach(), stop() and generation (an integer that
             changes when the encoder's pipe is recreated).
    route    a route.Relay. Injected so no credential is reachable here.
    probe    an independent media probe with frames() -> bool and audio() ->
             bool. It decodes what the receiver gets, not what the encoder
             emitted. A running process or an HTTP 200 is not readiness.
    """

    MAX_RECOVERY = 2
    READY_TIMEOUT = 20.0
    READY_INTERVAL = 0.25

    def __init__(self, encoder, route=None, probe=None,
                 clock: Callable[[], float] = time.monotonic,
                 ready_timeout: float = READY_TIMEOUT):
        self.encoder = encoder
        self.route = route
        self.probe = probe
        self._clock = clock
        self._ready_timeout = ready_timeout
        self._phase = Phase.IDLE
        self._source: Optional[MediaSource] = None
        self._route_id: Optional[str] = None
        self._recovery = 0
        self._gates_open = False
        self._published = False
        self._transport_generation = -1
        from collections import deque
        self._notes = deque(maxlen=32)
        self.cancel = threading.Event()
        self._report = None

    # -------------------------------------------------------------- inspect

    @property
    def phase(self) -> Phase:
        return self._phase

    @property
    def source(self) -> Optional[MediaSource]:
        return self._source

    @property
    def gates_open(self) -> bool:
        return self._gates_open

    @property
    def route_id(self) -> Optional[str]:
        return self._route_id

    @property
    def preview(self) -> bool:
        """The encoder is attached, whether or not anything is published."""
        return self._source is not None

    @property
    def publisher_running(self) -> bool:
        return self.route is not None and self.route.ready()

    def view(self) -> dict:
        return {
            "phase": self._phase.value,
            "source": None if self._source is None else self._source.label,
            "gates": self._gates_open,
            "preview": self.preview,
            "published": self._published,
        }

    # ------------------------------------------------------------ transitions

    def start(self) -> None:
        """Idle -> Starting -> Ready. A route is obtained first.

        Ready is only reached with a running publisher and an independent
        probe that decoded advancing frames and audio. A partial startup is
        torn down on every exception, so a failed start never leaves a
        publisher or an encoder behind.
        """
        if self._phase not in (Phase.IDLE, Phase.READY, Phase.RECOVERING):
            raise ProgramError("cannot start from %s" % self._phase.value)
        self._phase = Phase.STARTING
        try:
            session = self.route.open(None) if self.route is not None else None
            self._route_id = None if session is None else session.session_id
            self.encoder.start_card()
            self._sync_transport()
            self._require_media("the waiting card")
            self._require_transport("the waiting card")
        except Exception:
            self._abort_startup()
            raise
        self._phase = Phase.READY

    def go_live(self, source: MediaSource) -> None:
        """Ready -> Live. Only an isolated source, only with the host's say-so.

        The publisher and the media are rechecked on the transition. Nothing
        is published until both hold.
        """
        if self._phase != Phase.READY:
            raise ProgramError("cannot go live from %s" % self._phase.value)
        if not source.isolated:
            raise ProgramError("this source cannot be isolated from unrelated content")
        try:
            self.encoder.attach(source)
            self._sync_transport()
            self._require_media("the cast")
            # The probe takes time, and buffered media can satisfy it while the
            # publisher is already gone. Both facts are rechecked here, after
            # the probe, never before it.
            self._require_transport("the cast")
        except Exception:
            try:
                self.encoder.detach()
            except Exception:
                self.stop("detach failed")
                raise ProgramError("Could not close capture") from None
            self._source = None
            self._gates_open = False
            self._published = False
            # A failed transition is not a live cast. The gates are closed
            # above; the supervisor decides whether to recover or to stop.
            self._recovery += 1
            self._phase = Phase.RECOVERING
            if self._recovery > self.MAX_RECOVERY:
                self.stop("recovery budget spent")
            raise
        self._source = source
        self._gates_open = True
        self._published = True
        self._recovery = 0
        self._phase = Phase.LIVE

    def gate(self, reason: str = "") -> None:
        """Live -> Ready. Picture and sound are gated before anything else.

        Title end, source change, popup, navigation, fullscreen loss and any
        loss of confidence all land here. The viewing route stays where it
        was, so the receiver keeps its link.
        """
        if self._phase != Phase.LIVE:
            return
        self._gates_open = self._published = False
        try:
            self.encoder.detach()
            self._sync_transport()
            self._require_media("the waiting card")
            self._require_transport("the waiting card")
        except Exception:
            self.fail("waiting card failed")
            raise
        self._source = None
        self._gates_open = False
        self._published = False
        self._phase = Phase.READY
        if reason:
            self._notes.append(reason)

    def fail(self, reason: str = "") -> None:
        """Live or Ready -> Recovering. Media gates close first, always."""
        if self._phase == Phase.ENDED:
            return
        try:
            self.encoder.detach()
        except Exception:
            self.stop("failed to close capture")
            return
        self._source = None
        self._gates_open = False
        self._published = False
        if self._recovery >= self.MAX_RECOVERY:
            self._notes.append("recovery budget spent: " + reason)
            self.stop("recovery gave up")
            return
        self._recovery += 1
        self._phase = Phase.RECOVERING
        self._notes.append(reason)

    def recover(self) -> None:
        """Recovering -> Ready, for the same route only.

        A changed viewing URL needs a new explicit handoff, so this raises
        rather than silently re-pointing the transport. A dead publisher is the
        usual reason to recover and is not a reason to refuse: _sync_transport
        restarts it on the encoder's current pipe.
        """
        if self._phase != Phase.RECOVERING:
            raise ProgramError("not recovering")
        if self._route_id is not None:
            session = getattr(self.route, "session", None) if self.route is not None else None
            if session is None or session.session_id != self._route_id:
                raise ProgramError(
                    "the viewing route changed; a new explicit handoff is required")
        if getattr(self.encoder, "stable_pipe", False):
            self.route.stop()
            self.encoder.stop()
            if hasattr(self.probe, "close"):
                self.probe.close()
        self.encoder.start_card()
        self._sync_transport()
        self._require_media("the waiting card")
        self._require_transport("the waiting card")
        self._phase = Phase.READY

    def stop(self, reason: str = "") -> StopReport:
        """Any -> Ended. Duplicate stops are harmless.

        The publisher is stopped explicitly and always, even when encoder
        teardown throws. Revocation is attempted and its result is reported
        honestly; local route state is retired either way.
        """
        report = StopReport()
        if self._report is not None:
            if "already ended" not in self._report.notes:
                self._report.notes.append("already ended")
            return self._report
        self.cancel.set()
        report.published = self._published
        self._published = self._gates_open = False
        try:
            self.encoder.stop()
            report.stopped_children = True
        except Exception as exc:  # noqa: BLE001
            report.notes.append("encoder stop: %s" % exc)
        if self.route is not None:
            try:
                self.route.stop()
                report.stopped_publisher = True
            except Exception as exc:  # noqa: BLE001
                report.notes.append("publisher stop: %s" % exc)
            if self._route_id is not None:
                try:
                    report.revoked_route = bool(self.route.revoke())
                except Exception as exc:  # noqa: BLE001
                    report.notes.append("revoke: %s" % exc)
                if not report.revoked_route:
                    report.notes.append("the viewing route was not revoked")
        self._source = None
        self._gates_open = False
        self._published = False
        self._route_id = None
        self._transport_generation = -1
        self._phase = Phase.ENDED
        if reason:
            report.notes.append(reason)
        self._report = report
        return report

    # ------------------------------------------------------------- internals

    def _require_transport(self, what: str) -> None:
        """The publisher is alive and still serving the session we opened.

        Checked after the probe, not before it: buffered media can satisfy the
        probe while the publisher is already gone, and a route replaced
        underneath us would otherwise be reported as a live cast on a link
        nobody is watching.
        """
        if self.route is None:
            return
        if not self.route.ready():
            raise ProgramError("the publisher stopped while " + what + " was being checked")
        session = getattr(self.route, "session", None)
        if self._route_id is not None:
            if session is None or session.session_id != self._route_id:
                raise ProgramError(
                    "the viewing route changed while " + what + " was starting")

    def _require_media(self, what: str) -> None:
        """Wait, briefly, for the receiver to decode.

        A cold ingest needs a moment: the publisher has to connect and the
        first frames have to arrive. A single immediate sample would fail on
        every cold start, so readiness is a bounded wait, not one probe. The
        deadline is wall clock, not the injected clock, so a test's fake clock
        cannot spin this loop.
        """
        if self.probe is None:
            raise ProgramError("no independent media probe is configured")
        deadline = time.monotonic() + self._ready_timeout
        verify = callable(getattr(type(self.probe), "expect", None)) and getattr(self.encoder, "stable_pipe", False)
        if verify:
            self.probe.expect(self.encoder.generation)
        frames = audio = False
        while True:
            if self.cancel.is_set():
                raise ProgramError("Cast cancelled")
            if verify:
                if self.encoder.fault or not self.encoder.alive() or self.encoder.ended:
                    raise ProgramError("Source or encoder stopped before verification")
                if not self.publisher_running:
                    raise ProgramError("Publisher stopped during verification")
            frames = self.probe.frames()
            if frames:
                audio = self.probe.audio()
                if audio and (not verify or self.encoder.emitted == self.encoder.generation):
                    return
            if time.monotonic() >= deadline:
                break
            self.cancel.wait(self.READY_INTERVAL)
        if not frames:
            raise ProgramError("the receiver did not decode advancing frames for " + what)
        raise ProgramError("the receiver decoded no audio for " + what)

    def _sync_transport(self) -> None:
        """Start or restart the publisher on the encoder's current pipe.

        The encoder recreates its pipe when the source changes, so the
        publisher is restarted with the new descriptor. The viewing route is
        untouched.
        """
        if self.route is None:
            return
        generation = getattr(self.encoder, "generation", 0)
        # An encoder whose pipe survives a source change must not have its
        # publisher restarted: that would reintroduce the gap it exists to
        # remove. It is asked explicitly rather than inferred.
        if getattr(self.encoder, "stable_pipe", False):
            if self.route.ready():
                return
            pipe = self.encoder.open_media_pipe()
            self.route.start(pipe)
            self._transport_generation = generation
            if not self.route.ready():
                raise ProgramError("the publisher did not start")
            return
        if self._transport_generation == generation and self.route.ready():
            return
        pipe = self.encoder.open_media_pipe()
        self.route.stop()
        self.route.start(pipe)
        self._transport_generation = generation
        if not self.route.ready():
            raise ProgramError("the publisher did not start")

    def _abort_startup(self) -> None:
        for step in (self.encoder.stop,):
            try:
                step()
            except Exception:  # noqa: BLE001 - startup already failed
                pass
        if self.route is not None:
            for step in (self.route.stop, self.route.revoke):
                try:
                    step()
                except Exception:  # noqa: BLE001
                    pass
        self._source = None
        self._route_id = None
        self._gates_open = False
        self._published = False
        self._transport_generation = -1
        self._phase = Phase.IDLE


def summarize(report: StopReport) -> str:
    """What actually succeeded, said plainly. Never a promise."""
    parts = []
    parts.append("output stopped" if report.stopped_children else "output may still be running")
    parts.append("publisher stopped" if report.stopped_publisher else "publisher may still be running")
    parts.append("route revoked" if report.revoked_route else "route not revoked")
    if report.published:
        parts.append("a cast was live")
    for note in report.notes:
        parts.append(note)
    return "; ".join(parts)