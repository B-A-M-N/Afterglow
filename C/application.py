"""The one application controller.

The packaged UI, the CLI and the tests all drive this. Nothing else starts a
cast, and nothing else decides what to do when the transport dies.

Supervision is the point. A cast is not "started and then forgotten": the
controller watches the publisher, the decoder and the source, and it either
recovers within a bounded budget or stops safely. A host is never left looking
at a live badge over a dead stream.

    app = Application(program, probe)
    app.start()
    app.go_live(MediaSource(path, "file", True, "Title"))
    app.supervise()          # blocks, recovering or stopping as needed
"""
from __future__ import annotations

import time
import threading
from dataclasses import dataclass, field
from typing import Callable, Optional

from .program import MediaSource, Phase, Program, ProgramError, StopReport


@dataclass
class Status:
    """What the controller last established. Never a promise."""
    phase: str = Phase.IDLE.value
    published: bool = False
    preview: bool = False
    source: Optional[str] = None
    recovered: int = 0
    stopped: bool = False
    notes: list = field(default_factory=list)


class Application:
    def __init__(self, program: Program, probe=None,
                 clock: Callable[[], float] = time.monotonic,
                 recover_interval: float = 0.5,
                 source_poll: float = 0.5):
        self.program = program
        self.probe = probe if probe is not None else getattr(program, "probe", None)
        self._clock = clock
        self._recover_interval = recover_interval
        self._source_poll = source_poll
        self._recoveries = 0
        self._notes: list = []
        self.lock = threading.RLock()
        self._attempts = 0
        self._watcher = None

    def watch(self):
        if self._watcher is None:
            self._watcher = threading.Thread(target=self.supervise, daemon=True)
            self._watcher.start()

    def view(self):
        return self.program.view()

    # -------------------------------------------------------------- inspect

    def status(self) -> Status:
        view = self.program.view()
        return Status(
            phase=view["phase"],
            published=bool(view["published"]),
            preview=bool(view["preview"]),
            source=view["source"],
            recovered=self._recoveries,
            stopped=self.program.phase == Phase.ENDED,
            notes=list(self._notes),
        )

    # ----------------------------------------------------------- transitions

    def start(self) -> None:
        with self.lock:
            self.program.start()

    def go_live(self, source: MediaSource) -> None:
        with self.lock:
            if self.program.phase == Phase.IDLE:
                self.start()
            if self.program.phase == Phase.LIVE:
                self.gate("switch")
            self.program.go_live(source)
            self._attempts = 0

    def gate(self, reason: str = "") -> None:
        with self.lock:
            self.program.gate(reason)

    def stop(self, reason: str = "") -> StopReport:
        self.program.cancel.set()
        with self.lock:
            return self.program.stop(reason)

    def close(self):
        report = self.stop("close")
        if self._watcher and self._watcher != threading.current_thread():
            self._watcher.join(3)
        try:
            if hasattr(self.probe, "close"):
                self.probe.close()
        finally:
            if hasattr(self.program.route, "close"):
                self.program.route.close()
        return report

    # ------------------------------------------------------------ supervision

    def supervise(self, deadline: Optional[float] = None,
                  on_event: Optional[Callable[[str], None]] = None) -> Status:
        """Watch the cast until it ends, recovering or stopping as needed.

        Returns when the program has stopped, or when the deadline passes. The
        caller decides what a deadline means; the controller never pretends a
        cast is healthy because it has not noticed yet.
        """
        def note(message: str) -> None:
            self._notes.append(message)
            if on_event is not None:
                on_event(message)

        while True:
            if deadline is not None and self._clock() >= deadline:
                note("the supervision deadline passed")
                return self.status()
            if self.program.cancel.is_set():
                self.stop("requested")
                return self.status()
            with self.lock:
                phase = self.program.phase
                if phase == Phase.ENDED:
                    return self.status()
                if phase == Phase.RECOVERING:
                    if not self._recover(note):
                        return self.status()
                elif phase in (Phase.LIVE, Phase.READY):
                    try:
                        if phase == Phase.LIVE and getattr(self.program.encoder, "ended", False) is True:
                            self.gate("source ended or capture lost")
                            note("waiting for a new selection")
                        else:
                            problem = self._live_problem()
                            if problem:
                                note(problem)
                                self.program.fail(problem)
                    except Exception:
                        self.program.fail("supervisor fault")
            self.program.cancel.wait(self._source_poll)

    def _live_problem(self) -> str:
        """Why a live cast is no longer live, or "" when it still is."""
        if getattr(self.program.encoder,"fault","") and getattr(self.program.encoder,"stable_pipe",False) is True:
            return "encoder fault"
        if not self.program.publisher_running:
            return "the publisher stopped"
        if self.probe is not None:
            if not self.probe.frames():
                return "the receiver stopped decoding frames"
            if not self.probe.audio():
                return "the receiver stopped decoding audio"
        return ""

    def _recover(self, note: Callable[[str], None]) -> bool:
        """One recovery attempt. False when the budget is spent."""
        if self._attempts >= Program.MAX_RECOVERY:
            note("the recovery budget is spent")
            self.program.stop("recovery gave up")
            return False
        self._attempts += 1
        try:
            self.program.recover()
        except Exception:
            note("recovery failed")
            self.program.cancel.wait(min(3, self._attempts * self._recover_interval))
            return True
        self._recoveries += 1
        note("recovered")
        return True