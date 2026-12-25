"""Independent receiver timing, format, cancellation and fault checks on a supplied kit."""
import hashlib
from pathlib import Path
import sys
import time
import subprocess
import threading
import os
from kit_test import lab,fixtures,wait
from endurance_check import Monitor,check


def run(root):
    from C.companion import create_application
    from C.program import MediaSource,ProgramError
    media=fixtures(root)
    for dest,track,scale,rate,extra in [
            ("silent","C","320:240",24,["-an"]),
            ("portrait","B","270:480",25,["-ac","1","-ar","44100","-c:a","aac"]),
            ("wide","A","640:270",60,["-c:a","aac"])]:
        subprocess.run(["ffmpeg","-nostdin","-v","error","-i",str(media/(track+".webm")),"-t","20",
            "-vf","scale="+scale+",setsar=1","-r",str(rate),"-c:v","libx264","-preset","ultrafast",*extra,
            str(media/(dest+".mp4"))],check=True)
    app=create_application(root/"companion.json")
    readers=[]
    try:
        app.start()
        app.watch()
        link=app.program.route.session.view_url
        for i in range(2):
            readers.append(Monitor(link))
        wait(lambda:all(r.matches("card") for r in readers),14,"two waiting receivers")
        for filename,color in (("wide","A"),("portrait","B"),("silent","C"),("wide","A")):
            src=MediaSource(str(media/(filename+".mp4")),"file",True,filename)
            seen=[None,None]
            def watch(r,i):
                while time.monotonic()-start<13:
                    frames=list(r.recent)[-3:]
                    if len(frames)==3 and all(t==color for t,h in frames):
                        seen[i]=time.monotonic()-start
                        return
                    time.sleep(.005)
            start=time.monotonic()
            tasks=[threading.Thread(target=watch,args=(r,i),daemon=True) for i,r in enumerate(readers)]
            for t in tasks:
                t.start()
            app.go_live(src)
            for t in tasks:
                t.join()
            check(all(seen),"title unavailable")
            check(link==app.program.route.session.view_url,"session change")
            print(filename,"seconds to 3 decoded color samples",*[round(s,3) for s in seen],
                  "reader spread",round(abs(seen[0]-seen[1]),3))
            if filename=="silent":
                wait(lambda:all(len(r.sounds)==12 and not any(r.sounds) and all(t=="C" for t,h in list(r.recent)[-5:])
                                for r in readers),6,"silent source has silent audio track")
            else:
                wait(lambda:all(r.matches(color) for r in readers),6,"colored moving picture with audio "+color)
            for r in readers:
                r.verify()
        app.gate()
        wait(lambda:all(r.matches("card") for r in readers),8,"both gated")
        check(app.status().recovered==0,"unexpected recovery")
        # Interrupt the pending transition, before it can return from the probe.
        def live():
            try:
                app.go_live(src)
            except ProgramError:
                pass
        for r in readers:
            r.stopping=True
        worker=threading.Thread(target=live)
        worker.start()
        wait(lambda:app.program.encoder._input is not None,1,"attach pending")
        start=time.monotonic()
        report=app.stop()
        worker.join(3)
        seconds=time.monotonic()-start
        check(seconds<4 and not worker.is_alive() and not app.status().published,"stop blocked by probe")
        check(report.revoked_route and report.stopped_children and report.stopped_publisher,"cleanup failed")
        print("PASS stop during switch",round(seconds,3))
    finally:
        app.close()
        for r in readers:
            r.close()


if __name__=="__main__":
    kit=Path(sys.argv[1]).resolve()
    check(hashlib.sha256(kit.read_bytes()).hexdigest()==sys.argv[3],"wrong file")
    print("ZIP",sys.argv[3])
    with lab(kit,Path(sys.argv[2]).resolve()) as (root,cfg):
        os.chdir(root)
        sys.path.insert(0,str(root))
        run(root)
