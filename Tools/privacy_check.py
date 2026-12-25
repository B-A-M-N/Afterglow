"""Audit a real packaged browser surface against unrelated private pixels and audio."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from kit_test import fixtures, lab, wait
from endurance_check import Monitor,check


def run(root):
    from C.browser import PrivateWindow
    from C.companion import create_application
    from C.program import MediaSource
    media=fixtures(root)
    app=create_application(root/"companion.json")
    private=PrivateWindow()
    monitor=None
    try:
        app.start()
        app.watch()
        link=app.program.route.session.view_url
        monitor=Monitor(link)
        monitor.audit=True
        wait(lambda:monitor.matches("card"),20,"waiting card")
        for reason,action in [
            ("pause","v.pause()"),
            ("element loss","v.remove()"),
            ("second video","document.body.append(document.createElement('video'))"),
            ("navigate","location.href='about:blank'"),
            ("fullscreen loss","document.exitFullscreen()"),
            ("popup","window.open('about:blank')"),
            ("source replacement","v.src='/private'; v.play()")]:
            private.open(file=media/"A.webm")
            def prepare():
                page=private.browser._page
                page.route("**/private",lambda r:r.fulfill(path=media/"B.webm",content_type="video/webm"))
                page.evaluate("""async () => {
                    let v=document.querySelector('video');
                    let a=document.createElement('audio');
                    a.src='/private';a.loop=true;document.body.append(a);
                    await a.play();
                    const banner=document.createElement('div');
                    banner.style='background:lime;position:fixed;inset:0;z-index:1000';
                    document.body.append(banner);
                }""")
                if reason=="fullscreen loss":
                    page.evaluate("document.querySelector('video').requestFullscreen()")
                check(page.evaluate("!document.querySelector('audio').paused"),"private control did not play")
                page.evaluate("() => {let v=document.querySelector('video');setTimeout(()=>{"+action+"},7500)}")
            private.pool.submit(prepare).result(timeout=12)
            triggered=time.monotonic()+7.5
            guard=private.capture()
            app.go_live(MediaSource("element","browser",True,"Controlled test",{"guard":guard}))
            wait(lambda:monitor.matches("A"),6,"approved A/V")
            check(time.monotonic()<triggered,"trigger preceded verified live output")
            wait(lambda:not guard.valid(),12,"capture revoked for "+reason)
            wait(lambda:app.view()["phase"]=="ready" and monitor.matches("card"),12,"silent card "+reason)
            monitor.verify()
            check(not monitor.private_pixels and not monitor.private_audio,"unapproved media reached reader")
            check(link==app.program.route.session.view_url and app.status().recovered==0,"changed or recovered link")
            print(reason,"last decoded noncard/sound after planned event, seconds",
                  round(monitor.last_picture-triggered,3),round(monitor.last_sound-triggered,3),flush=True)
        monitor.stopping=True
        check(app.stop().revoked_route,"uncertain shutdown")
        print("PASS frames",monitor.frame,"samples",monitor.samples,"private dominant colors/frequencies",monitor.private_pixels,monitor.private_audio)
    finally:
        private.close()
        app.close()
        if monitor:
            monitor.close()


if __name__=="__main__":
    kit=Path(sys.argv[1]).resolve()
    digest=hashlib.sha256(kit.read_bytes()).hexdigest()
    check(digest==sys.argv[3],"wrong ZIP")
    print(digest)
    with lab(kit,Path(sys.argv[2]).resolve()) as (root,cfg):
        os.chdir(root)
        sys.path.insert(0,str(root))
        run(root)
