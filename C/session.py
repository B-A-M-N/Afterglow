"""One session owner.

Everything that changes what is on screen, on the room screen, or on the wire
goes through this object, one action at a time, on a monotonic clock. There is
no log tailing and no tag: a command has to arrive through the session, which
means the sender had the session capability.

Two facts this replaces in the lab helper:

  * the tag was embedded in the world, so any client could print it and drive
    the host's browser;
  * entering a room emitted "Stop" but the reader kept accepting commands
    afterwards, so a stop was advisory.

Here a stop ends the session. A new session needs a new capability.
"""
from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Dict, Optional, Tuple

# The action schema is fixed and small. Anything else is refused before it
# reaches a browser or an encoder.
ACTIONS = frozenset({
    "open",        # arg: an https URL the user typed
    "library",     # arg: index into the user's own library
    "bookmark",    # arg: index into user-managed bookmarks
    "pick",        # arg: index, accessibility navigation of the current list
    "prev", "next",
    "back", "reload",
    "play", "pause", "sound", "fullscreen",
    "stop",        # always reachable: end the cast, keep the session
    "end",         # close the companion and revoke the route
})


class State(str, Enum):
    IDLE = "idle"
    STARTING = "starting"
    READY = "ready"
    LIVE = "live"
    RECOVERING = "recovering"
    ENDED = "ended"


class Refused(Exception):
    """An action the session will not perform."""


@dataclass(frozen=True)
class Action:
    kind: str
    arg: Optional[str] = None
    seq: int = 0
    issued: float = 0.0


@dataclass
class Capability:
    """A fresh, short-lived capability. Never a shared constant."""
    token: str
    issued: float
    expires: float

    def valid(self, now: float) -> bool:
        return now <= self.expires


class Session:
    """Serialized actions, one owner, one clock.

    handlers maps an action kind to a callable. A handler raises to refuse.
    Every handler runs under the session lock, in arrival order.
    """

    def __init__(self, ttl: float = 6 * 3600.0, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._lock = threading.RLock()
        self._handlers: Dict[str, Callable[[Optional[str]], None]] = {}
        self._capability: Optional[Capability] = None
        self._ttl = ttl
        self._seq = 0
        self._state = State.IDLE
        self._started = clock()
        self._last_action = ""
        self._log: list = []
        self._stopped = False
        self._halted = False

    # ------------------------------------------------------------- plumbing

    @property
    def state(self) -> State:
        with self._lock:
            return self._state

    @property
    def stopped(self) -> bool:
        with self._lock:
            return self._stopped

    def set_state(self, state: State) -> None:
        with self._lock:
            self._state = state

    def now(self) -> float:
        return self._clock()

    def new_capability(self) -> Capability:
        """Mint a capability. The caller decides how it reaches the operator."""
        with self._lock:
            now = self._clock()
            self._capability = Capability(secrets.token_urlsafe(32), now, now + self._ttl)
            return self._capability

    def _check(self, token: Optional[str]) -> None:
        if self._stopped:
            raise Refused("the session has ended")
        cap = self._capability
        if cap is None:
            raise Refused("no session capability")
        if token != cap.token:
            raise Refused("bad capability")
        if not cap.valid(self._clock()):
            raise Refused("the session capability expired")

    def on(self, kind: str, handler: Callable[[Optional[str]], None]) -> None:
        if kind not in ACTIONS:
            raise ValueError("unknown action %r" % kind)
        self._handlers[kind] = handler

    # --------------------------------------------------------------- submit

    def submit(self, kind: str, arg: Optional[str] = None,
               token: Optional[str] = None) -> Action:
        """Accept, sequence and run one action. Refusal raises and changes nothing."""
        if kind not in ACTIONS:
            raise Refused("unknown action")
        with self._lock:
            self._check(token)
            if kind == "stop":
                # Always reachable, in every state, including a broken one.
                return self._run(kind, arg)
            if self._state in (State.ENDED,):
                raise Refused("the session has ended")
            if kind == "end":
                self._run(kind, arg)
                self._stopped = True
                self._state = State.ENDED
                return self._log[-1]
            if kind in ("open", "library", "bookmark", "pick", "prev", "next", "back", "reload"):
                if self._state == State.LIVE:
                    raise Refused("stop the cast before navigating")
            if kind in ("play", "pause", "sound", "fullscreen") and self._state != State.LIVE:
                raise Refused("nothing is live")
            return self._run(kind, arg)

    def _run(self, kind: str, arg: Optional[str]) -> Action:
        handler = self._handlers.get(kind)
        if handler is None:
            raise Refused("this build does not support %s" % kind)
        self._seq += 1
        action = Action(kind, arg, self._seq, self._clock())
        handler(arg)
        self._last_action = kind
        self._log.append(action)
        if len(self._log) > 200:
            del self._log[:100]
        return action

    # -------------------------------------------------------------- control

    def stop(self) -> None:
        """The dedicated stop. Reachable without a capability on purpose: it
        must work when the capability is lost, the browser is wedged, or the
        operator's focus is elsewhere.

        A duplicate stop is harmless: the handler runs once.
        """
        with self._lock:
            if self._stopped or self._halted:
                return
            self._halted = True
            handler = self._handlers.get("stop")
            if handler is not None:
                handler(None)
            self._seq += 1
            self._log.append(Action("stop", None, self._seq, self._clock()))
            self._last_action = "stop"

    def history(self) -> Tuple[Action, ...]:
        with self._lock:
            return tuple(self._log)

    def reset(self) -> None:
        """Drop session material. Used after a stop so nothing is reused."""
        with self._lock:
            self._capability = None
            self._seq = 0
            self._log.clear()
            self._last_action = ""
            self._stopped = False
            self._halted = False


@dataclass
class View:
    """What the operator sees. Safe to render, contains no secret."""
    state: State
    detail: str
    elapsed: float = 0.0
    route: Optional[str] = None
    last_action: str = ""
    published: bool = False

    @classmethod
    def of(cls, session: "Session", detail: str = "", route: Optional[str] = None,
           published: bool = False) -> "View":
        return cls(
            state=session.state,
            detail=detail,
            elapsed=session.now() - session._started,
            route=route,
            last_action=session._last_action,
            published=published,
        )