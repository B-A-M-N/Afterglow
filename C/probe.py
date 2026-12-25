"""Receive the same HLS presentation as a viewer without URL-bearing child arguments."""
import threading
import time


class FfprobeMediaProbe:
    def __init__(self, url, binary=None, timeout=20, min_frames=3):
        self._url = url
        self.timeout = timeout
        self.min_frames = min_frames
        self._thread = None
        self._cancel = threading.Event()
        self.stamp = self.expected = None
        self.v = self.a = self.count = 0
        self.error = ""

    def expect(self, generation):
        self.expected = generation & 255

    def close(self):
        self._cancel.set()
        if self._thread:
            self._thread.join(5)
        self._thread = None
        self.v = self.a = self.count = 0
        self.stamp = None

    def _read(self, cancel):
        import av
        import numpy as np
        av.logging.set_level(av.logging.PANIC)
        while not cancel.is_set():
            try:
                url = self._url()
                if not url:
                    return
                with av.open(url, timeout=(4,4), options={"live_start_index":"-2","analyzeduration":"500000","probesize":"512000"}) as stream:
                    last = {}
                    for f in stream.decode():
                        if cancel.is_set():
                            return
                        if f.time is None or f.time <= last.get(type(f), -1000):
                            continue
                        last[type(f)] = f.time
                        now = time.monotonic()
                        if isinstance(f, av.VideoFrame):
                            y = np.frombuffer(f.planes[0],dtype=np.uint8).reshape(-1,f.planes[0].line_size)
                            code = sum((1<<i) for i in range(8) if y[f.height-5:f.height-1,i*8+1:i*8+7].mean()>112)
                            self.count = self.count+1 if code==self.stamp else 1
                            self.stamp, self.v = code, now
                        elif isinstance(f, av.AudioFrame):
                            self.a = now
                        self.error = ""
            except Exception as exc:
                self.error = type(exc).__name__
            cancel.wait(.3)

    def frames(self):
        if self._thread is None:
            self._cancel = threading.Event()
            self._thread = threading.Thread(target=self._read,args=(self._cancel,),daemon=True)
            self._thread.start()
        return self.count >= self.min_frames and (self.expected is None or self.expected == self.stamp) and time.monotonic()-self.v < 6

    def audio(self):
        return time.monotonic()-self.a < 6 and self.a > 0
