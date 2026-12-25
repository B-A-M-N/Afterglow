"""Loopback authorization test using a packaged controller and one owned MediaMTX."""
import hashlib
import sys
import os
import time
import urllib.request as http
from urllib.parse import urljoin,urlsplit,urlencode,parse_qsl
from urllib.error import HTTPError
from pathlib import Path
from kit_test import lab, fixtures, wait
from endurance_check import Monitor, check


class LocalOnly(http.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        old,new=urlsplit(req.full_url),urlsplit(newurl)
        check((old.scheme,old.netloc,old.path)==(new.scheme,new.netloc,new.path),"unsafe redirect")
        print("redirect",code,"fields",sorted(k.split("=")[0][:20] for k in new.query.split("&") if "=" in k))
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def request(url,deny=False):
    try:
        with http.build_opener(LocalOnly).open(url, timeout=6) as response:
            check(not deny and response.status==200, "unexpected success or HTTP status")

            return response.read()
    except HTTPError as exc:
        check(deny and exc.code in (401,403), "unexpected HTTP status "+str(exc.code))
        print("HTTP denied",exc.code)
        exc.close()


def child(url):
    lines = request(url).decode().splitlines()
    part = next(s for s in lines if s and not s.startswith("#"))
    result = urljoin(url, part)
    check(urlsplit(result).netloc==urlsplit(url).netloc,"off-origin child")
    return result


def trial(root):
    import av
    av.logging.set_level(av.logging.PANIC)
    from C.companion import create_application
    from C.program import MediaSource
    from C.route import new_session_id
    import C
    check(Path(C.__file__).parent.parent==root,"wrong package")
    media=fixtures(root)
    app=create_application(root/"companion.json")
    route=app.program.route
    decisions=[]
    authorize=route.registry.authorize
    def observed(action,path,user,password):
        allowed=authorize(action,path,user,password)
        decisions.append((action,allowed))
        return allowed
    route.registry.authorize=observed
    readers=[]
    try:
        app.start()
        app.watch()
        check(route.published(),"ingest unavailable")
        check(("publish",True) in decisions and ("read",True) in decisions,"no successful control")
        url=route.session.view_url
        grant=route._grant
        other=route.registry.issue(new_session_id(),120)
        pid=route._publisher.pid
        arguments=(Path("/proc")/str(pid)/"cmdline").read_bytes()
        env=(Path("/proc")/str(pid)/"environ").read_bytes()
        for secret in (grant.publish_pass,grant.read_pass,grant.session_id):
            check(secret.encode() not in arguments+env,"worker disclosed credential")
        check(b"PYTHONPATH="+os.fsencode(root)+b"\0" in env and b"-P\0" in arguments,"incorrect module path")
        print("PASS private worker launch and packaged import path")
        target=route.endpoints.rtmp+"/"+other.session_id+"?user=host&pass="+other.read_pass
        # Keep the blocking RTMP handshake out of the callback interpreter.
        import subprocess
        refusal=subprocess.run([sys.executable,"-I","-c", """
import av, sys
av.logging.set_level(av.logging.PANIC)
try:
    with av.open(sys.stdin.read(), "w", format="flv",timeout=5) as writer:
        writer.add_stream("libx264",rate=24)
        writer.start_encoding()
except av.error.FFmpegError:
    sys.exit(42)
"""],input=target,text=True,capture_output=True,timeout=14)
        check(refusal.returncode==42,"invalid publish result")
        check(other.read_pass not in refusal.stdout+refusal.stderr,"failure leaked secret")
        check(("publish",False) in decisions,"no publish rejection callback")
        print("PASS viewer publish denied at auth callback")
        playlist=child(url)
        segment=child(playlist)
        for address in (url,playlist,segment):
            print("resource fields",sorted(k.split("=")[0][:20] for k in urlsplit(address).query.split("&") if "=" in k))
            check(grant.read_pass in address,"no child authorization")
            check(request(address),"empty resource")
            for key in [other.read_pass,grant.publish_pass]:
                n=len(decisions)
                # A MediaMTX session query parameter is itself a read grant.
                # Test fresh authorization without transferring that bearer.
                parts=urlsplit(address)
                fresh=parts._replace(query=urlencode([(k,v) for k,v in parse_qsl(parts.query) if k!="session"])).geturl()
                request(fresh.replace(grant.read_pass,key),True)
                if address==url:
                    check(("read",False) in decisions[n:],"missing read refusal")
                else:
                    print("HTTP refusal by", "callback" if ("read",False) in decisions[n:] else "HLS session manager")
        route.registry.revoke(other.session_id)
        print("PASS master, child playlist and segment enforced distinct read authority")
        app.go_live(MediaSource(str(media/"A.webm"),"file",True,"A"))
        for i in range(2):
            readers.append(Monitor(url))
            wait(lambda:readers[-1].matches("A"),14,"reader "+str(i+1)+" advancing A/V")
        app.go_live(MediaSource(str(media/"C.webm"),"file",True,"C"))
        wait(lambda:all(r.matches("C") for r in readers),14,"same two readers advanced to C")
        check(route.session.view_url==url,"view changed")
        for r in readers:
            r.verify()
            r.stopping=True
        # Advance both deadline clocks. Let the real watcher handle expiry.
        n=len(decisions)
        route.registry._clock=route._clock=lambda:grant.expires_at+1
        request(url,True)
        check(("read",False) in decisions[n:],"expiry denial ambiguous")
        wait(lambda:all(not r.worker.is_alive() for r in readers),22,"active readers retired after forced grant expiry")
        check(not route.registry.live(),"live grant after expiry")
        for old in (playlist,segment):
            try:
                with http.build_opener(LocalOnly).open(old,timeout=6) as resp:
                    raise AssertionError("session still readable after expiry")
            except HTTPError as exc:
                print("Retired HLS bearer HTTP",exc.code)
                check(exc.code in (401,403,404,410),"ambiguous retirement")
        report=app.stop()
        check(report.revoked_route and report.stopped_publisher and report.stopped_children,"incomplete cleanup")
        request(url,True)
        check(not http.urlopen(route.endpoints.api+"/v3/paths/list",timeout=5).read().count(grant.session_id.encode()),"remaining path")
        print("PASS confirmed retirement and cleanup")
    finally:
        app.close()
        for r in readers:
            r.close()


if __name__=="__main__":
    file=Path(sys.argv[1]).resolve()
    check(hashlib.sha256(file.read_bytes()).hexdigest()==sys.argv[3],"ZIP hash mismatch")
    print(sys.argv[3])
    with lab(file,Path(sys.argv[2]).resolve()) as (root,cfg):
        os.chdir(root)
        sys.path.insert(0,str(root))
        trial(root)
    print("PASS")

