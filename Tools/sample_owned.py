"""Sample only the specified lab runner and its direct descendants by role. Linux."""
import os
import sys
from pathlib import Path
import time
import json


def alive(pid):
    return Path("/proc",str(pid)).is_dir()


def role(pid):
    args=Path("/proc",str(pid),"cmdline").read_bytes().split(b"\0")
    if b"C.publishers.ffmpeg_rtmp" in args:
        return "publisher"
    if b"C.companion" in args:
        return "host_encoder"
    if os.path.basename(args[0]) in (b"ffmpeg",b"mediamtx"):
        return os.path.basename(args[0]).decode()
    return "other"


def children(pid):
    result=set()
    for f in Path("/proc",str(pid),"task").glob("*/children"):
        try:
            result.update(map(int,f.read_text().split()))
        except FileNotFoundError:
            pass
    return result


def snapshot(pid):
    order={pid}
    row={}
    for i in range(3):
        upcoming=set()
        for p in order:
            try:
                name="reader" if pid==p else role(p)
                if name=="other":
                    continue
                f=Path("/proc",str(p),"status").read_text()
                row[name]=sum(int(s.split()[1]) for s in f.splitlines() if s.startswith("VmRSS:"))
                upcoming|=children(p)
            except (OSError,ValueError,IndexError):
                pass
        order=upcoming
    return row


def identity(pid):
    try:
        args=Path("/proc",str(pid),"cmdline").read_bytes()
        if b"Tools/endurance_check.py" in args or b"Tools/long_playback.py" in args:
            return Path("/proc",str(pid),"stat").read_text().split()[21]
    except OSError:
        pass
    return None


if __name__=="__main__":
    runners={int(k):identity(int(k)) for k in sys.argv[1:]}
    if not runners or not all(runners.values()):
        raise SystemExit("Only pass running trial PIDs")
    start=time.monotonic()
    while time.monotonic()-start<7300:
        data={p:snapshot(p) for p in runners if identity(p)==runners[p]}
        if not data:
            break
        print(round(time.monotonic()-start),json.dumps(data),flush=True)
        time.sleep(30)
