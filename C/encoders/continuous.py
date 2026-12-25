"""A single paced program output. A gate drops the whole source, including its queues."""
import os
import threading
import subprocess
import time
import queue
from fractions import Fraction
from .ffmpeg import EncoderConfig as ContinuousConfig
from ..program import ProgramError


def number(s):
    return int(str(s).replace("k", "000").replace("M", "000000"))


class _PipeReader:
    """Non-seekable wrapper so PyAV never invokes seek() on a Windows pipe."""
    def __init__(self, stream):
        self._stream = stream

    def read(self, size=-1):
        return self._stream.read(size)


class _PipeWriter:
    """Non-seekable writer wrapper so PyAV never invokes seek() on a Windows pipe."""
    def __init__(self, stream):
        self._stream = stream

    def write(self, data):
        return self._stream.write(data)

    def flush(self):
        return self._stream.flush()


class Decoder:
    """Bounded A/V pairs. Only this decoder can write to its own private queues."""
    def __init__(self, src, c):
        self.src = src
        self.guard = src.spec.get("guard") if src.kind == "browser" else None
        self.closed = threading.Event()
        self.frames = queue.Queue(maxsize=8)
        self.eof = False
        self.failed = False
        self.offset = float(src.spec.get("offset", 0))
        self.sent = 0
        self.fps = c.fps
        self.last = time.monotonic()
        self.process = None
        if src.kind == "browser":
            if self.guard is None or not self.guard.valid():
                raise ProgramError("No approved media capture")
            args = ["-f", "webm", "-i", "pipe:0"]
        elif src.kind == "file" and os.path.isfile(src.source_id):
            args = ["-ss", str(self.offset), "-protocol_whitelist", "file,pipe", "-i", src.source_id]
        else:
            raise ProgramError("Choose a local file or an authorized video element")
        # Normalize both streams on the same clock. No intermediate movie file.
        args += ["-map", "0:v:0", "-map", "0:a:0?", "-vf",
                 f"fps={c.fps},scale={c.width}:{c.height}:force_original_aspect_ratio=decrease,"
                 f"pad={c.width}:{c.height}:(ow-iw)/2:(oh-ih)/2,setsar=1",
                 "-pix_fmt", "yuv420p", "-c:v", "rawvideo", "-threads", "2",
                 "-af", "aresample=48000:async=1:first_pts=0", "-ac", "2",
                 "-c:a", "pcm_s16le", "-f", "nut", "pipe:1"]
        from ..preflight import find_ffmpeg
        binary = (find_ffmpeg() or c.binary) if c.binary == "ffmpeg" else c.binary
        self.process = subprocess.Popen([binary, "-nostdin", "-loglevel", "error",
                                         "-probesize", "512k", "-analyzeduration", "1000000"] + args,
                                        stdin=self.guard.reader if self.guard else subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if self.guard:
            self.guard.connect()
        self.thread = threading.Thread(target=self._decode, daemon=True)
        self.thread.start()

    def _decode(self):
        import av
        try:
            with av.open(_PipeReader(self.process.stdout), format="nut", options={"analyzeduration":"1","probesize":"32768"}) as reader:
                have_audio = bool(reader.streams.audio)
                videos, pcm = [], bytearray()
                size = 48000 // self.fps * 4
                for frame in reader.decode():
                    if self.closed.is_set():
                        return
                    if isinstance(frame, av.AudioFrame):
                        pcm.extend(bytes(frame.planes[0])[:frame.samples * 4])
                    else:
                        videos.append(frame)
                    if len(pcm) > 48000 * 8 or len(videos) > self.fps * 2:
                        raise ValueError("excessive track skew")
                    while videos and (not have_audio or len(pcm) >= size):
                        pair = (videos.pop(0), bytes(pcm[:size]) if have_audio else bytes(size))
                        del pcm[:size]
                        while not self.closed.is_set():
                            try:
                                self.frames.put(pair, timeout=.1)
                                break
                            except queue.Full:
                                pass
            self.failed = self.process.wait(timeout=2) != 0
        except Exception:
            self.failed = not self.closed.is_set()
        finally:
            self.eof = True

    def close(self):
        self.closed.set()
        if self.guard:
            self.guard.cancel()
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.thread.join(2)
        self.process.stdout.close()


class ContinuousEncoder:
    stable_pipe = True

    def __init__(self, config=None, workdir=None):
        self.config = c = config or ContinuousConfig()
        if c.fps not in (24, 25, 30, 48, 50, 60) or any(
                x % 2 or not 64 <= x <= 4096 for x in (c.width, c.height)):
            raise ProgramError("Invalid output dimensions or rate")
        self._lock = threading.Lock()
        self._halt = threading.Event()
        self._reader = self._thread = self._input = None
        self.generation = 0
        self.emitted = -1
        self.ended = False
        self.fault = ""
        self.position = 0
        self.sequence = 0

    def alive(self):
        return self._thread is not None and self._thread.is_alive()

    def start_card(self):
        if self.alive():
            self.detach()
            return
        self.stop()
        self._halt.clear()
        self.fault = ""
        self._reader, writer = os.pipe()
        self._thread = threading.Thread(target=self._pump, args=(writer,), daemon=True)
        self._thread.start()

    def open_media_pipe(self):
        if self._reader is None:
            raise ProgramError("No output pipe")
        return self._reader

    def attach(self, source):
        new = Decoder(source, self.config)
        self._replace(new)

    def _replace(self, new):
        with self._lock:
            old, self._input = self._input, new
            self.generation += 1
            self.ended = False
            self.emitted = -1
        if old:
            old.close()

    def detach(self):
        self._replace(None)

    def stop(self):
        self._halt.set()
        self.detach()
        if self._reader is not None:
            os.close(self._reader)
            self._reader = None
        if self._thread:
            self._thread.join(timeout=2)
            if self.alive():
                raise ProgramError("Encoder is still draining")
            self._thread = None

    def _pump(self, writer):
        import av
        import numpy as np
        c = self.config
        try:
            with os.fdopen(writer, "wb", buffering=0) as fd, av.open(_PipeWriter(fd), "w", format="flv", options={"flush_packets":"1"}) as mux:
                vs = mux.add_stream("libx264", rate=c.fps)
                vs.width, vs.height = c.width, c.height
                vs.pix_fmt = "yuv420p"
                vs.bit_rate = number(c.video_bitrate)
                vs.options = {"preset": c.preset, "tune":"zerolatency", "sc_threshold":"0"}
                vs.codec_context.gop_size = c.fps
                au = mux.add_stream("aac", rate=48000)
                au.layout = "stereo"
                au.bit_rate = number(c.audio_bitrate)
                n = 48000 // c.fps
                card = np.full((c.height*3//2,c.width),128,dtype=np.uint8)
                card[:c.height] = 30
                blank = bytes(n * 4)
                tick, base = 0, time.monotonic()
                while not self._halt.wait(max(0, base + tick / c.fps - time.monotonic())):
                    pair = None
                    with self._lock:
                        dec = self._input
                        if dec and not self.ended:
                            if dec.guard and not dec.guard.valid():
                                self.ended = True
                            else:
                                try:
                                    pair = dec.frames.get_nowait()
                                    dec.last = time.monotonic()
                                    dec.sent += 1
                                    self.position = dec.offset + dec.sent / c.fps
                                except queue.Empty:
                                    if dec.eof or time.monotonic()-dec.last > 4:
                                        self.ended = True
                        if pair or dec is None:
                            self.emitted = self.generation
                        generation = self.generation
                    if pair is None:
                        vf, pcm = av.VideoFrame.from_ndarray(card,format="yuv420p"), blank
                    else:
                        vf, pcm = pair
                    # Tiny luma sequence in the lower overscan area. The receiver
                    # checks the active generation, including a silent card.
                    stamp = generation & 255
                    plane = np.frombuffer(vf.planes[0], dtype=np.uint8).reshape(-1,vf.planes[0].line_size)
                    for i in range(8):
                        plane[c.height-6:c.height,i*8:i*8+8] = 190 if stamp >> i & 1 else 40
                    vf.pts, vf.time_base = tick, Fraction(1,c.fps)
                    vf.pict_type = 0
                    af = av.AudioFrame.from_ndarray(np.frombuffer(pcm,dtype=np.int16).reshape(1,-1), format="s16", layout="stereo")
                    af.sample_rate, af.pts, af.time_base = 48000, tick*n, Fraction(1,48000)
                    for stream, frame in ((vs,vf),(au,af)):
                        for packet in stream.encode(frame):
                            mux.mux(packet)
                    tick += 1
                    self.sequence = tick
        except Exception as exc:
            if not self._halt.is_set():
                self.fault = type(exc).__name__
