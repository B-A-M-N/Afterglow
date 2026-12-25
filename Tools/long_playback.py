"""Long single-source trial. Looping diagnostic fixture in a single file, no external footage."""
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
import math
from pathlib import Path
from kit_test import lab,fixtures,wait
from endurance_check import Monitor,check


def main():
    kitfile=Path(sys.argv[1]).resolve()
    minutes=float(sys.argv[3]) if len(sys.argv)>3 else 90
    check(0<minutes<300,"invalid duration")
    digest=hashlib.sha256(kitfile.read_bytes()).hexdigest()
    check(digest==sys.argv[4],"ZIP hash mismatch")
    print("Single title",digest,minutes,flush=True)
    with lab(kitfile,Path(sys.argv[2]).resolve()) as (kit,cfg):
        media=fixtures(kit)
        cfg["encoder"].update(width=1280,height=720,fps=30,video_bitrate="2500k")
        (kit/"companion.json").write_text(json.dumps(cfg))
        src=media/"long.webm"
        subprocess.run(["ffmpeg","-v","error","-nostdin","-stream_loop",str(math.ceil(minutes*60/39)),
                        "-i",str(media/"A.webm"),"-t",str(minutes*60),"-c","copy",str(src)],check=True)
        out=kit/"result"
        link=kit/"watch"
        with out.open("w") as log:
            host=subprocess.Popen([sys.executable,"-B","-u","-m","C.companion","start","--authorized",
                                   "--source",str(src),"--link-file",str(link)],cwd=kit,stderr=log,stdout=log)
        observer=None
        try:
            wait(lambda:"Live" in out.read_text(),50,"long source live")
            observer=Monitor(link.read_text())
            wait(lambda:observer.matches("A"),14,"A/V detected")
            start=time.monotonic()
            total=minutes*60
            last=0
            misses=0
            while time.monotonic()-start<total+25:
                time.sleep(.5)
                t=time.monotonic()-start
                observer.verify()
                check(host.poll() is None,"host exited")
                if observer.matches("card") and t>total-10:
                    break
                misses=0 if observer.matches("A") else misses+1
                check(misses<8,"missing expected markers")
                if t-last>=30:
                    print(round(t,2),observer.frame,observer.samples,observer.gaps,flush=True)
                    last=t
            check(observer.matches("card"),"did not return to card after EOF")
            check(observer.frame>=(total-10)*30,"insufficient decoded video")
            check(observer.samples>=(total-10)*48000,"insufficient decoded audio")
            check("recovery" not in out.read_text(),"unexpected recovery")
            observer.stopping=True
            host.send_signal(signal.SIGTERM)
            check(host.wait(timeout=20)==0 and not link.exists(),"Signal cleanup")
            print("PASS",digest,minutes,"minutes",observer.frame,observer.samples,observer.gaps,flush=True)
        finally:
            if observer:
                observer.close()
            if host.poll() is None:
                host.terminate()
                host.wait(timeout=15)


if __name__=="__main__":
    main()
