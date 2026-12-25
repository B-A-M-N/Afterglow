"""Disposable, loopback-only acceptance environment. Launched from outside the checkout."""
import argparse
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from contextlib import contextmanager


@contextmanager
def lab(kit, binary):
    with tempfile.TemporaryDirectory(prefix="ag-private-") as temp:
        root = Path(temp)
        with zipfile.ZipFile(kit) as archive:
            archive.extractall(root)
        package = root/"Afterglow"
        with socket.socket() as s1, socket.socket() as s2, socket.socket() as s3, socket.socket() as s4:
            for sock in (s1,s2,s3,s4):
                sock.bind(("127.0.0.1",0))
            api, rtmp, hls, auth = [f"127.0.0.1:{s.getsockname()[1]}" for s in (s1,s2,s3,s4)]
        (root/"lab.yml").write_text(f"""logLevel: warn
authMethod: http
authHTTPAddress: http://{auth}/auth
api: true
apiAddress: {api}
rtmp: true
rtmpAddress: {rtmp}
hls: true
hlsAddress: {hls}
hlsVariant: mpegts
hlsSegmentCount: 4
hlsSegmentDuration: 1s
moq: false
webrtc: false
rtsp: false
srt: false
paths:
  all_others:
    source: publisher
""")
        config = dict(relay=dict(kind="mediamtx",api="http://"+api,rtmp="rtmp://"+rtmp,hls="http://"+hls,auth="http://"+auth+"/auth"),
                      encoder=dict(width=640,height=360,fps=30,video_bitrate="900k"))
        (package/"companion.json").write_text(json.dumps(config))
        child = subprocess.Popen([binary,str(root/"lab.yml")],cwd=root, stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            time.sleep(.4)
            assert child.poll() is None, "private relay startup failed"
            yield package, config
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(4)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


def fixtures(root):
    p = root / "Media"
    p.mkdir()
    for name, col, freq in [('A','red',440), ('B','blue',880), ('C','lime',660)]:
        subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',f'color=c={col}:s=640x360:r=30',
                        '-f','lavfi','-i',f'sine=frequency={freq}:sample_rate=48000',
                        '-vf',"drawbox=x=0:y=0:w=140:h=80:c=black:t=fill,drawtext=text='%{n}':x=4:y=5:fontsize=44:fontcolor=white",
                        '-t','40','-c:v','libvpx-vp9','-deadline','realtime','-cpu-used','8','-threads','4',
                        '-g','30','-c:a','libopus',str(p/(name+'.webm'))],check=True)
    return p



def wait(check, timeout, description):
    until = time.monotonic()+timeout
    while time.monotonic()<until:
        if check():
            print("PASS", description, flush=True)
            return
        time.sleep(.15)
    raise AssertionError(description)


def cli_trial(kit, folder):
    import signal
    args = [sys.executable,"-B","-m","C.companion"]
    subprocess.run(args+["setup","--loopback","--config","local.json"],cwd=kit,check=True)
    subprocess.run(args+["doctor","--config","local.json"],cwd=kit,check=True)
    subprocess.run(args+["doctor"],cwd=kit,check=True)
    link = kit/"link"
    log = kit/"cli.txt"
    with log.open("w") as out:
        proc = subprocess.Popen(args+["start","--authorized","--source", str(folder/"A.webm"),"--link-file",str(link)],cwd=kit, stdout=out,stderr=out)
    try:
        wait(lambda: "Live" in log.read_text() or proc.poll() is not None, 55,"CLI completed startup")
        assert proc.poll() is None and link.exists(), log.read_text()
        url = link.read_text()
        assert url not in log.read_text() and link.stat().st_mode & 0o777 == 0o600
        import av
        av.logging.set_level(av.logging.PANIC)
        with av.open(url,timeout=6) as stream:
            seen = set()
            for frame in stream.decode():
                if isinstance(frame,av.VideoFrame):
                    if frame.to_ndarray(format="rgb24")[180,320,0]>160:
                        seen.add("red")
                elif frame.to_ndarray().max()>.01:
                    seen.add("audio")
                if len(seen)==2:
                    break
                assert time.monotonic()-started < 80
        assert len(seen)==2
        print("PASS CLI new HLS receiver decoded red and non-silent audio",flush=True)
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(15)==0 and not link.exists() and "Revoked" in log.read_text()
        print("PASS CLI signal cleanup",flush=True)
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(18)
        print(log.read_text()[-400:])


if __name__=="__main__":
    if hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest()!=sys.argv[3]:
        raise SystemExit("wrong ZIP")
    started = time.monotonic()
    with lab(sys.argv[1],sys.argv[2]) as (kit, cfg):
        folder=fixtures(kit)
        cli_trial(kit,folder)
