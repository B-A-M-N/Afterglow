"""Measure decoded transitions in two independent HLS receivers. No display interpolation."""
import os
import sys
import time
import hashlib
import threading
import json
from pathlib import Path
from kit_test import lab,fixtures,wait
from endurance_check import check


class Receiver:
    def __init__(self,url):
        self.url=url
        self.events={"video":[],"audio":[]}
        self.stopping=False
        self.error=""
        self.worker=threading.Thread(target=self.run,daemon=True)
        self.worker.start()

    def run(self):
        import av
        import numpy as np
        av.logging.set_level(av.logging.PANIC)
        last={}
        try:
            with av.open(self.url,timeout=6,options={"live_start_index":"-2"}) as read:
                for frame in read.decode():
                    if self.stopping:
                        return
                    now=time.monotonic()
                    if isinstance(frame,av.VideoFrame):
                        kind="video"
                        px=frame.to_ndarray(format="rgb24")[frame.height//2,frame.width//2]
                        marker="card" if px.max()<70 else ("A","C","B")[px.argmax()]
                    else:
                        kind="audio"
                        x=frame.to_ndarray()[0].astype(float)
                        marker="card"
                        if np.abs(x).max()>.01:
                            freq=np.argmax(abs(np.fft.rfft(x)))*frame.sample_rate/len(x)
                            marker=min(((440,"A"),(880,"B"),(660,"C")),key=lambda item:abs(item[0]-freq))[1]
                    if last.get(kind)!=marker:
                        self.events[kind].append((marker,frame.time,now))
                        last[kind]=marker
        except Exception as exc:
            self.error=type(exc).__name__

    def saw(self,marker,after):
        check(self.worker.is_alive() and not self.error,"reader died")
        return all(seq and seq[-1][0]==marker and seq[-1][2]>=after for seq in self.events.values())


def run(root):
    from C.companion import create_application
    from C.program import MediaSource
    media=fixtures(root)
    app=create_application(root/"companion.json")
    readers=[]
    try:
        app.start()
        app.watch()
        first=time.monotonic()
        for _ in range(2):
            readers.append(Receiver(app.program.route.session.view_url))
        wait(lambda:all(r.saw("card",first) for r in readers),12,"both readers receive a cold card")
        print("initial receiver times", [round(r.events["video"][0][2]-first,3) for r in readers])
        for mark in ("A","card","B","card","C","card"):
            started=time.monotonic()
            if mark=="card":
                app.gate()
            else:
                app.go_live(MediaSource(str(media/(mark+".webm")),"file",True,mark))
            wait(lambda:all(r.saw(mark,started) for r in readers),10,"transition "+mark)
            latencies=[]
            av_offsets=[]
            for r in readers:
                video=r.events["video"][-1]
                audio=r.events["audio"][-1]
                latencies.append(round(video[2]-started,4))
                av_offsets.append(round(audio[1]-video[1],4))
            print(json.dumps(dict(target=mark,decoder_latency=latencies,
                    decoder_spread=round(abs(latencies[0]-latencies[1]),4),audio_minus_video_pts=av_offsets)))
            check(max(abs(x) for x in av_offsets)<.125,"A/V transition mismatch")
        for r in readers:
            r.stopping=True
        check(app.status().recovered==0 and app.stop().revoked_route,"unexpected recovery or cleanup failure")
        print("PASS")
    finally:
        app.close()
        for r in readers:
            r.stopping=True
            r.worker.join(10)


if __name__=="__main__":
    file=Path(sys.argv[1]).resolve()
    check(hashlib.sha256(file.read_bytes()).hexdigest()==sys.argv[3],"wrong candidate")
    print("ZIP",sys.argv[3])
    with lab(file,Path(sys.argv[2]).resolve()) as (root,cfg):
        cfg["encoder"].update(width=1280,height=720,video_bitrate="2500k")
        (root/"companion.json").write_text(json.dumps(cfg))
        os.chdir(root)
        sys.path.insert(0,str(root))
        run(root)
