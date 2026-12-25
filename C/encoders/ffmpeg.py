"""A concrete encoder: ffmpeg writes MPEG-TS to a pipe.

The encoder owns one ffmpeg process per source. Changing the source recreates
the process and therefore the pipe, which is why the encoder reports a
generation and the program restarts the publisher with the new descriptor.
The viewing route is never recreated, so a receiver keeps its link; the ingest
reconnects, which is a real limitation and is stated here rather than hidden
behind the word "clean".

The waiting card is a generated colour source with a silent stereo track, so
the transport is alive and the receiver decodes something before any title is
attached.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from typing import Callable, Optional

from ..program import MediaSource, ProgramError



@dataclass(frozen=True)
class EncoderConfig:
    binary: str = "ffmpeg"
    width: int = 1280
    height: int = 720
    fps: int = 30
    video_bitrate: str = "2500k"
    audio_bitrate: str = "128k"
    preset: str = "veryfast"
    card_colour: str = "0x101018"


class FFmpegEncoder:
    def __init__(self, config: Optional[EncoderConfig] = None,
                 spawn: Optional[Callable] = None):
        self.config = config or EncoderConfig()
        self._spawn = spawn or subprocess.Popen
        self._proc = None
        self._source: Optional[MediaSource] = None
        self._generation = 0

    # ------------------------------------------------------------- inspect

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def source(self) -> Optional[MediaSource]:
        return self._source

    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    # ----------------------------------------------------------- transport

    def command(self, source: Optional[MediaSource]) -> list:
        """The ffmpeg command line for one source. Exposed for tests."""
        from ..preflight import find_ffmpeg
        c = self.config
        binary = (find_ffmpeg() or c.binary) if c.binary == "ffmpeg" else c.binary
        cmd = [binary, "-hide_banner", "-loglevel", "error", "-re"]
        if source is None:
            cmd += ["-f", "lavfi",
                    "-i", "color=c=%s:s=%dx%d:r=%d" % (c.card_colour, c.width, c.height, c.fps),
                    "-f", "lavfi",
                    "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
        elif source.kind == "file":
            cmd += ["-i", source.source_id]
        else:
            raise ProgramError("this encoder only accepts a local file source")
        cmd += ["-c:v", "libx264", "-preset", c.preset, "-b:v", c.video_bitrate,
                "-pix_fmt", "yuv420p", "-g", str(c.fps * 2),
                "-c:a", "aac", "-b:a", c.audio_bitrate, "-ar", "48000",
                "-f", "mpegts", "pipe:1"]
        return cmd

    def open_media_pipe(self) -> int:
        """The read end of the encoder's media output, for the publisher."""
        if self._proc is None or self._proc.stdout is None:
            raise ProgramError("the encoder is not running")
        return self._proc.stdout.fileno()

    # ------------------------------------------------------------- control

    def start_card(self) -> None:
        self._restart(None)

    def attach(self, source: MediaSource) -> None:
        self._restart(source)

    def detach(self) -> None:
        self._restart(None)

    def stop(self) -> None:
        proc, self._proc = self._proc, None
        self._source = None
        if proc is None:
            return
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except Exception:  # noqa: BLE001 - teardown must continue
                pass
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(6)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    def _restart(self, source: Optional[MediaSource]) -> None:
        self.stop()
        self._proc = self._spawn(self.command(source),
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self._source = source
        self._generation += 1