"""Exercise an immutable ZIP through its real local web host console in Xvfb."""
import argparse
import hashlib
import os
import sys
import time
import json
import subprocess
import threading
import urllib.request
import urllib.error
from pathlib import Path
from collections import deque
from kit_test import fixtures, lab, wait


def check(value, message):
    if not value:
        raise AssertionError(message)


REQUIRED_TARGETS = ("list", "perm", "go_live", "share", "pause", "resume",
                    "copy", "stop", "preview")


def target_point(snapshot, name, index=None):
    """Window-relative center of a named widget from the read-only layout IPC.

    Pure and X-free so geometry resolution is unit-testable. Validates that the
    widget rectangle lies inside the reported client area before any click.
    """
    check(isinstance(snapshot, dict), "layout snapshot is not a dict")
    widgets = snapshot.get("widgets") or {}
    rect = widgets.get(name)
    check(isinstance(rect, dict), "layout is missing target widget " + name)
    x, y, w, h = (int(rect[k]) for k in ("x", "y", "w", "h"))
    width, height = int(snapshot["width"]), int(snapshot["height"])
    check(w > 0 and h > 0, "zero-sized target widget " + name)
    check(x >= 0 and y >= 0 and x + w <= width and y + h <= height,
          "widget %s rect %s outside window %sx%s" % (name, rect, width, height))
    if index is not None:
        rows = rect.get("rows") or {}
        box = rows.get(str(index))
        check(box is not None, "row %d not visible in listbox" % index)
        bx, by, bw, bh = (int(v) for v in box)
        check(bw > 0 and bh > 0 and bx >= 0 and by >= 0, "bad row bbox %s" % (box,))
        return x + bx + min(40, max(4, bw // 4)), y + by + bh // 2
    return x + w // 2, y + h // 2


class Monitor:
    def __init__(self, link):
        self.frame = 0
        self.audit = False
        self.private_pixels = 0
        self.private_audio = 0
        self.last_picture = self.last_sound = 0.
        self.last_media = {}
        self.samples = 0
        self.recent = deque(maxlen=15)
        self.sounds = deque(maxlen=12)
        self.stop = threading.Event()
        self.gaps = dict(video=0.,audio=0.,arrival=0.)
        self.max_skew = 0.
        self.error = ""
        self.link = link
        self.stopping = False
        self.worker = threading.Thread(target=self.read,daemon=True)
        self.worker.start()

    def read(self):
        import av
        import numpy as np
        previous = {}
        try:
            av.logging.set_level(av.logging.PANIC)
            with av.open(self.link, timeout=(8,8), options={"live_start_index":"-2"}) as stream:
                for f in stream.decode():
                    if self.stop.is_set():
                        return
                    key = "video" if isinstance(f,av.VideoFrame) else "audio"
                    now = time.monotonic()
                    pts = f.time
                    if key in previous:
                        delta = pts-previous[key][0]
                        check(delta>0,"non-monotonic "+key)
                        self.gaps[key]=max(self.gaps[key],delta)
                        self.gaps["arrival"]=max(self.gaps["arrival"],now-previous[key][1])
                    previous[key]=(pts,now)
                    self.last_media[key]=now
                    if len(previous)==2:
                        self.max_skew=max(self.max_skew,abs(previous["audio"][0]-previous["video"][0]))
                    if key=="video":
                        self.frame+=1
                        if self.audit or self.frame%3==0:
                            a=f.to_ndarray(format="rgb24")
                            color=a[f.height//2,f.width//2,:].astype(int)
                            title="card" if max(color)<70 else ("A","C","B")[int(color.argmax())]
                            if self.audit:
                                # Approved A is red. Green and blue are both private.
                                self.private_pixels += int(title in ("B","C"))
                                if title!="card":
                                    self.last_picture = now
                            marker=hashlib.blake2s(a[:f.height//2:2, :f.width:2].tobytes(),digest_size=4).digest()
                            self.recent.append((title,marker))
                    else:
                        self.samples+=f.samples
                        x=f.to_ndarray()[0].astype(float)
                        freq=0 if abs(x).max()<0.003 else np.argmax(abs(np.fft.rfft(x)))*f.sample_rate/len(x)
                        if self.audit and freq:
                            self.last_sound=now
                            self.private_audio+=int(abs(freq-880)<50)
                        self.sounds.append(freq)

            if not self.stop.is_set() and not self.stopping:
                self.error="unexpected end of presentation"
        except Exception as exc:
            self.error=type(exc).__name__

    def matches(self,title):
        freq={"A":440,"B":880,"C":660,"card":0}[title]
        frames=list(self.recent)[-5:]
        return (len(frames)==5 and all(t==title for t,h in frames) and
                (title=="card" or len(set(h for t,h in frames))>1) and
                len(self.sounds)>=5 and all(abs(f-freq)<45 for f in list(self.sounds)[-5:]))

    def verify(self):
        check(self.worker.is_alive() and not self.error,"reader lost: "+self.error)
        check(self.gaps["video"]<.055 and self.gaps["audio"]<.034 and self.gaps["arrival"]<6,"gap "+str(self.gaps))

    def close(self):
        self.stop.set()
        self.worker.join(10)


SELECTORS = {
    "go_live": "#btn-go-live", "share": "#btn-share", "pause": "#btn-pause",
    "resume": "#btn-resume", "copy": "#btn-copy", "stop": "#btn-stop",
    "preview": "#btn-preview", "open": "#btn-open", "perm": "#perm",
}


def trial(package, media, seconds, report, browser=False, fault=False):
    from C.ipc import ControlClient
    from playwright.sync_api import sync_playwright

    def x(*args):
        return subprocess.check_output(["xdotool",*map(str,args)],stderr=subprocess.DEVNULL,text=True).strip()

    log=package/"window.log"
    env=dict(os.environ,AFTERGLOW_NO_AUTO_OPEN="1")
    with log.open("w") as f:
        proc=subprocess.Popen([sys.executable,"-B","-m","C.companion","window","--source",str(media)],
                              cwd=package,stdout=f,stderr=f,env=env)
    monitor=None
    ui_browser=None
    pw=None
    page=None
    base=None
    session_token=None
    def api(method, path, body=None):
        data=None if body is None else json.dumps(body).encode("utf-8")
        headers={"X-Afterglow-Token":session_token or ""}
        if data is not None:
            headers["Content-Type"]="application/json"
        req=urllib.request.Request((base or "")+path,data=data,headers=headers,method=method)
        with urllib.request.urlopen(req,timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    def web_state():
        return api("GET","/api/state")
    def layout():
        return ipc.call("layout")
    def click_target(name):
        sel=SELECTORS[name]
        # Normal click auto-waits until DOM reflects enabled state from the
        # server; force-clicking a stale disabled <button> swallows the event.
        page.locator(sel).click(timeout=15000)
        time.sleep(.12)
    def link():
        click_target("copy")
        wait(lambda:bool(web_state().get("link")),6,"link available after Copy")
        value=web_state()["link"]
        wait(lambda:page.locator("#link-box").input_value()==value,5,"link box synced")
        return value
    def state():
        return ipc.call("status")
    def phase(name):
        s=state()
        return s["phase"]==name and not s["busy"] and not s["stopping"]
    def select(index):
        page.locator(".lib-row").nth(index).click(timeout=10000)
        wait(lambda:web_state()["library"][index]["selected"] is True,8,"library row selected")
    def share(web=False):
        # Ticking permission is a real host click; never do it if already ticked.
        if not web_state().get("permission"):
            click_target("perm")
        wait(lambda:web_state().get("permission") is True,5,"permission confirmed")
        click_target("share" if web else "go_live")
        wait(lambda:phase("live"),45,"Go live via window")
    def status(title):
        wait(lambda:monitor.matches(title),12,"audience video and audio "+title)
        monitor.verify()
        check(original==link(),"viewer link changed")
        check(proc.poll() is None,"window exited")
    def pause():
        click_target("pause")
        wait(lambda:phase("ready"),18,"waiting card")
        status("card")
    try:
        wait(lambda:"Control directory" in log.read_text() or proc.poll() is not None,12,"window startup")
        directory=next(line.split()[-1] for line in log.read_text().splitlines() if line.startswith("Control directory"))
        ipc=ControlClient(directory)
        wait(lambda:(Path(directory)/"web-session.json").is_file(),8,"web session info")
        info=json.loads((Path(directory)/"web-session.json").read_text())
        base=info["url"]
        session_token=info["token"]
        pw=sync_playwright().start()
        ui_browser=pw.chromium.launch(headless=False,args=["--window-size=1280,900"])
        context=ui_browser.contexts[0] if ui_browser.contexts else ui_browser.new_context(viewport={"width":1200,"height":860})
        page=context.pages[0] if context.pages else context.new_page()
        page.set_viewport_size({"width":1200,"height":860})
        page.goto(base+"/#t="+session_token,wait_until="domcontentloaded")
        wait(lambda:page.locator(".lib-row").count()>0,10,"web console library rendered")
        # Verify read-only IPC layout returns real DOM rects from the web page.
        wait(lambda:all(n in (layout().get("widgets") or {}) for n in REQUIRED_TARGETS),8,"layout IPC rects")
        snap=layout()
        for name in REQUIRED_TARGETS:
            target_point(snap,name)
        report["layout_targets"]="ipc:layout"
        select(0)
        wait(lambda:page.locator("#btn-go-live").is_disabled(),5,"Go live disabled before permission")
        refused=api("POST","/api/start",{"mode":"file"})
        check(not refused.get("ok") and phase("idle"),"Go live must require permission (UI and server)")
        share()
        original=link()
        monitor=Monitor(original)
        status("A")
        started=time.monotonic()
        cycles=0
        while True:
            pause()
            if not cycles:
                click_target("resume")
                wait(lambda:phase("live"),22,"resume")
                status("A")
                pause()
            for i,title in [(1,"B"),(2,"C"),(0,"A")]:
                select(i)
                share()
                status(title)
                if i:
                    pause()
            cycles+=1
            elapsed=time.monotonic()-started
            def rss(pid):
                return int(next(line.split()[1] for line in Path(f"/proc/{pid}/status").read_text().splitlines() if line.startswith("VmRSS:")))
            report.update(host_rss_kb=rss(proc.pid),monitor_rss_kb=rss(os.getpid()),seconds=round(elapsed,2),cycles=cycles,frames=monitor.frame,audio_samples=monitor.samples,
                          gaps=dict(monitor.gaps),max_demux_skew=monitor.max_skew,
                          reader_alive=monitor.worker.is_alive(),recoveries=state()["recovered"])
            print(json.dumps(report),flush=True)
            if elapsed>=seconds:
                break
        check(report["recoveries"]==0,"unexpected recovery during ordinary switches")
        if browser:
            pause()
            select(1)
            click_target("preview")
            wait(lambda:state()["ready_browser"],26,"private Chromium preview")
            status("card")
            share(True)
            status("B")
            # Simulate an actual browser exit, with no command to the companion.
            chrome=x("search","--onlyvisible","--name","Private preview").splitlines()[-1]
            x("windowfocus",chrome,"key","ctrl+w")
            wait(lambda:phase("ready"),20,"capture lost")
            status("card")
            report["browser"]="video and audio then gated"
        if fault:
            if phase("ready"):
                select(0)
                share()
                status("A")
            children=[]
            for thread in Path(f"/proc/{proc.pid}/task").glob("*/children"):
                try:
                    children.extend(int(pid) for pid in thread.read_text().split())
                except FileNotFoundError:
                    pass
            workers=[pid for pid in set(children) if Path(f"/proc/{pid}/cmdline").exists() and b"C.publishers.ffmpeg_rtmp" in Path(f"/proc/{pid}/cmdline").read_bytes()]
            check(len(workers)==1,"worker identity")
            check(Path(f"/proc/{workers[0]}/cwd").resolve()==package,"worker cwd")
            os.kill(workers[0],9)
            wait(lambda:state()["recovered"]>0 and phase("ready"),50,"supervised recovery")
            check(original==link(),"changed URL on recovery")
            report["original_recovered"]=monitor.worker.is_alive() and monitor.matches("card")
            report["recoveries"]=state()["recovered"]
            if not report["original_recovered"]:
                monitor.close()
                monitor=Monitor(original)
                status("card")
            select(1)
            share()
            status("B")
            pause()
            report["recovery_verified"]=True
        check(original not in log.read_text(),"link in output")
        monitor.stopping=True
        click_target("stop")
        wait(lambda:phase("idle"),24,"stop and reset")
        try:
            with urllib.request.urlopen(original,timeout=5) as resp:
                raise AssertionError("revoked grant still accepted")
        except urllib.error.HTTPError as error:
            check(error.code in (401,403),"ambiguous refusal "+str(error.code))
        wait(lambda:not monitor.worker.is_alive(),12,"open audience reader retired")
        report["revoked"]=True
        api("POST","/api/close",{})
        check(proc.wait(timeout=18)==0,"window teardown")
        print("PASS window exit",flush=True)
    finally:
        if monitor:
            print("monitor",monitor.error,monitor.gaps, list(monitor.sounds)[-3:], [x[0] for x in list(monitor.recent)[-3:]])
            monitor.close()
        if proc.poll() is None:
            try:
                print("last state",state())
                api("POST","/api/close",{})
                proc.wait(timeout=15)
            except Exception:
                proc.terminate()
                proc.wait(5)
        if ui_browser is not None:
            try:
                ui_browser.close()
            except Exception:
                pass
        if pw is not None:
            try:
                pw.stop()
            except Exception:
                pass
        print("window log", [l[:100] for l in log.read_text().splitlines() if "Error" in l or "Exception" in l][:6])


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("kit",type=Path)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--minutes",type=float,default=120)
    parser.add_argument("--sha256",required=True)
    parser.add_argument("--hd",action="store_true")
    parser.add_argument("--browser",action="store_true")
    parser.add_argument("--fault",action="store_true")
    args=parser.parse_args()
    check(args.minutes>=0 and args.minutes<360,"duration must fit grant lifetime")
    report=dict(kit=hashlib.sha256(args.kit.read_bytes()).hexdigest(),requested=args.minutes)
    check(report["kit"]==args.sha256,"ZIP hash mismatch")
    report.update(script=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),profile="loopback",
                  size="1280x720" if args.hd else "640x360",fps=30)
    print(report)
    with lab(args.kit,args.binary) as (kit,cfg):
        if args.hd:
            cfg["encoder"].update(width=1280,height=720,video_bitrate="2500k")
            (kit/"companion.json").write_text(json.dumps(cfg))
        os.chdir(kit)
        sys.path.insert(0,str(kit))
        from C import ipc
        check(Path(ipc.__file__).is_relative_to(kit),"import from development tree")
        trial(kit,fixtures(kit),args.minutes*60,report,args.browser,args.fault)
    print("PASS",json.dumps(report))


if __name__=="__main__":
    main()
