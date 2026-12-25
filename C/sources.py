"""The isolated A/V source: one display, one sink, nothing else.

The browser runs on a dedicated X display and writes to a dedicated Pulse sink.
The encoder captures from those two and from nothing else, so a second window,
a notification, the host's own audio or the host's desktop cannot reach the
cast. That is the whole point of the isolation, and it is why this is a
separate module rather than a flag on the encoder.

A URL field would let anything be typed in. Whole-desktop capture would let
anything appear. Neither is a substitute for browsing, and neither is offered
here.
"""
from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from typing import List, Optional


class IsolationError(Exception):
    """The capture path cannot be proven isolated, so nothing is captured."""


@dataclass(frozen=True)
class IsolatedDisplay:
    """A dedicated display and a dedicated sink."""

    display: str                 # e.g. ":99"
    sink: str                    # e.g. "afterglow.monitor"
    width: int = 1280
    height: int = 720
    fps: int = 30

    # ------------------------------------------------------------- arguments

    def video_args(self) -> List[str]:
        """Capture the display, at its origin, at its own size."""
        return ["-f", "x11grab",
                "-framerate", str(self.fps),
                "-video_size", "%dx%d" % (self.width, self.height),
                "-i", "%s.0+0,0" % self.display]

    def audio_args(self) -> List[str]:
        """Capture the sink, not the default device."""
        return ["-f", "pulse", "-i", self.sink]

    def input_args(self) -> List[str]:
        return self.video_args() + self.audio_args()

    # ------------------------------------------------------------ inspection

    def display_present(self) -> bool:
        if shutil.which("xdpyinfo") is None:
            return False
        result = subprocess.run(["xdpyinfo", "-display", self.display],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=10)
        return result.returncode == 0

    def sink_present(self) -> bool:
        if shutil.which("pactl") is None:
            return False
        result = subprocess.run(["pactl", "list", "short", "sinks"],
                                capture_output=True, text=True, timeout=10)
        if result.returncode != 0:
            return False
        return any(line.split("\t")[0] == self.sink
                   for line in result.stdout.splitlines() if line.strip())

    def visible_windows(self) -> int:
        """How many mapped windows the display has.

        One is the browser. More than one means something else is on the
        display, and anything on that display is capturable.
        """
        if shutil.which("xdotool") is None:
            return -1
        result = subprocess.run(
            ["xdotool", "search", "--onlyvisible", "--display", self.display,
             "--name", "."],
            capture_output=True, text=True, timeout=10)
        if result.returncode != 0:
            return -1
        return len([line for line in result.stdout.splitlines() if line.strip()])

    # -------------------------------------------------------------- verdict

    def check(self) -> None:
        """Raise unless the capture path is exactly what it claims to be."""
        if not self.display_present():
            raise IsolationError(
                "the dedicated display %s is not running" % self.display)
        if not self.sink_present():
            raise IsolationError(
                "the dedicated sink %s is not present" % self.sink)
        windows = self.visible_windows()
        if windows != 1:
            raise IsolationError(
                "%d windows are visible on %s; the cast would capture them"
                % (windows, self.display))


def describe(display: str, sink: str, width: int = 1280, height: int = 720,
             fps: int = 30) -> IsolatedDisplay:
    return IsolatedDisplay(display=display, sink=sink, width=width,
                           height=height, fps=fps)


def from_spec(spec: dict) -> Optional[IsolatedDisplay]:
    """Rebuild the capture description from a serialized source spec."""
    if not spec or spec.get("kind") != "browser":
        return None
    display = spec.get("display", "")
    sink = spec.get("sink", "")
    if not display or not sink:
        return None
    return IsolatedDisplay(display=display, sink=sink,
                           width=int(spec.get("width", 1280)),
                           height=int(spec.get("height", 720)),
                           fps=int(spec.get("fps", 30)))