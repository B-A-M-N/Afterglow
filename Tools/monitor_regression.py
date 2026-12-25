"""Failure controls for the decoded presentation monitor. No network needed."""
import subprocess
import tempfile
import time
import os
from pathlib import Path
from endurance_check import Monitor,check
from kit_test import wait


def main():
    with tempfile.TemporaryDirectory() as d:
        target=Path(d)/"jump.mkv"
        subprocess.run(["ffmpeg","-v","error","-nostdin","-f","lavfi","-i",
            "testsrc=size=128x96:rate=30:duration=3","-vf","select='not(between(n,20,49))'",
            "-vsync","0","-c:v","ffv1",str(target)],check=True)
        observer=Monitor(str(target))
        wait(lambda:not observer.worker.is_alive(),6,"test reader reached early EOF")
        check(observer.gaps["video"]>1 and observer.frame==60,"lost PTS gap")
        check(observer.error,"early EOF not flagged")
        try:
            observer.verify()
        except AssertionError:
            print("PASS bad timeline rejected",observer.gaps["video"])
        else:
            raise AssertionError("false pass on early EOF")
        observer.recent.clear()
        observer.recent.extend([("A",b"same")]*5)
        observer.sounds.extend([440]*5)
        check(not observer.matches("A"),"frozen picture")
        observer.recent.extend([("A",i) for i in range(5)])
        check(observer.matches("A"),"good moving control")
        observer.sounds.extend([880]*5)
        check(not observer.matches("A"),"wrong audio")
        observer.sounds.extend([0]*5)
        check(not observer.matches("A"),"unexpected silence")
        observer.recent.extend([("card",b"same")]*5)
        check(observer.matches("card"),"silent card control")
        observer.sounds.extend([440]*5)
        check(not observer.matches("card"),"card leaked audio")
        observer.close()
        print("PASS freeze, mismatched audio, missing audio and audible card rejected")


if __name__=="__main__":
    main()
