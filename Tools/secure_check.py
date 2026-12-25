"""Local TLS contract rehearsal. Test-issued CA and memory-only credentials."""
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import parse_qs,urlsplit
import hashlib
import json
import os
import secrets
import ssl
import sys
import socket
import threading
import time
import subprocess
import tempfile
import zipfile
import urllib.request
import urllib.error
from kit_test import wait,fixtures
from endurance_check import check, Monitor

# Give both PyAV processes the private fixture CA, without modifying system trust.
TRUST = """
import av
av.logging.set_level(av.logging.PANIC)
original_open=av.open
def fixture_open(url,*args,**kwargs):
    if isinstance(url,str) and url.startswith(("https://","rtmps://")):
        opts=kwargs.setdefault("options",{})
        if url.startswith("rtmps://") and opts.get("tls_verify")!="1":
            raise ValueError("missing RTMPS verification")
        opts["ca_file"]="fixture.crt"
        opts["tls_verify"]="1"
    return original_open(url,*args,**kwargs)
av.open=fixture_open
"""


def main(root,binfile):
    from C.application import Application
    from C.program import Program,MediaSource
    from C.encoders.continuous import ContinuousEncoder,ContinuousConfig
    from C.route import RoutePolicy
    from C.relay import RelayProfile,OperatorRelay
    from C.probe import FfprobeMediaProbe
    import keyring
    import av
    import C
    check(Path(C.__file__).parent.parent==root,"wrong source")
    subprocess.run(["openssl","req","-new","-newkey","rsa:2048","-nodes","-x509","-days","1",
                    "-subj","/CN=127.0.0.1","-addext","subjectAltName=IP:127.0.0.1",
                    "-keyout","fixture.key","-out","fixture.crt"],check=True,capture_output=True)
    os.environ["SSL_CERT_FILE"]=str(root/"fixture.crt")
    push=secrets.token_urlsafe(24)
    revoke=secrets.token_urlsafe(24)
    keyring.get_password=lambda service,user: {"host":push,"host.revoke":revoke}.get(user) if service=="lab" else None
    active=set()
    retired=set()
    counts={"read":0,"publish":0,"delete":0}
    class Auth(BaseHTTPRequestHandler):
        def log_message(self,*_):
            pass
        def do_POST(self):
            data=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            query=parse_qs(data.get("query",""))
            action=data.get("action")
            path=data["path"]
            username=data.get("user") or query.get("user",[""])[0]
            secret=data.get("password") or query.get("pass",[""])[0]
            ok=False
            if action=="publish" and path not in retired and username=="host" and secrets.compare_digest(secret,push):
                active.add(path)
                ok=True
            elif action=="read" and path in active:
                ok=True
            if ok:
                counts[action]+=1
            self.send_response(200 if ok else 401)
            self.end_headers()
        def do_DELETE(self):
            sid=self.path.lstrip("/")
            ok=self.headers.get("Authorization")=="Bearer "+revoke and sid in active
            if ok:
                active.remove(sid)
                retired.add(sid)
                counts["delete"]+=1
            self.send_response(204 if ok else 403)
            self.end_headers()

    auth=ThreadingHTTPServer(("127.0.0.1",0),Auth)
    api=ThreadingHTTPServer(("127.0.0.1",0),Auth)
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain("fixture.crt","fixture.key")
    api.socket=tls.wrap_socket(api.socket,server_side=True)
    for server in (auth,api):
        threading.Thread(target=server.serve_forever,daemon=True).start()
    with socket.socket() as a, socket.socket() as b:
        a.bind(("127.0.0.1",0))
        b.bind(("127.0.0.1",0))
        ing,view=a.getsockname()[1],b.getsockname()[1]
    Path("lab.yml").write_text(f"""logLevel: warn
authMethod: http
authHTTPAddress: http://127.0.0.1:{auth.server_port}/auth
api: false
rtmp: true
rtmpEncryption: strict
rtmpsAddress: 127.0.0.1:{ing}
rtmpServerKey: fixture.key
rtmpServerCert: fixture.crt
hls: true
hlsEncryption: true
hlsServerKey: fixture.key
hlsServerCert: fixture.crt
hlsAddress: 127.0.0.1:{view}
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
    mtx=subprocess.Popen([binfile,"lab.yml"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    app=reader=None
    try:
        time.sleep(.7)
        check(mtx.poll() is None,"secure relay startup")
        media=fixtures(root)
        profile=RelayProfile("lab",f"https://127.0.0.1:{view}/{{session}}/index.m3u8",
            f"rtmps://127.0.0.1:{ing}/{{session}}","lab","host",90,("python3","-m","C.publishers.ffmpeg_rtmp"),
            f"https://127.0.0.1:{api.server_port}/{{session}}")
        def spawn(command,**kwargs):
            check(command[4]=="C.publishers.ffmpeg_rtmp","unexpected command")
            hook=TRUST+"\nfrom C.publishers.ffmpeg_rtmp import main\nraise SystemExit(main())"
            return subprocess.Popen(command[:3]+["-c",hook]+command[5:],**kwargs)
        exec(TRUST,{})
        route=OperatorRelay(profile,RoutePolicy(True,True,True,True),spawn=spawn)
        probe=FfprobeMediaProbe(lambda: route.session.view_url if route.session else "")
        app=Application(Program(ContinuousEncoder(ContinuousConfig(width=640,height=360,fps=30)),
                                route,probe,ready_timeout=20),probe)
        app.start()
        app.watch()
        url=route.session.view_url
        check(counts["publish"]==1 and counts["read"]>0,"missing read/ingest control")
        app.go_live(MediaSource(str(media/"B.webm"),"file",True,"B"))
        reader=Monitor(url)
        wait(lambda:reader.matches("B"),15,"RTMPS ingest and HTTPS audience video and audio")
        reader.verify()
        reader.stopping=True
        report=app.stop()
        check(report.revoked_route and not active and counts["delete"]==1,"invalid HTTPS revocation")
        try:
            with urllib.request.urlopen(url,timeout=8):
                raise AssertionError("old link accepted")
        except urllib.error.HTTPError as e:
            check(e.code in (401,403),"ambiguous grant refusal")
        wait(lambda:not reader.worker.is_alive(),15,"active reader retired")
        print("PASS private TLS rehearsal",counts)
    finally:
        print("operations",counts)
        if app:
            app.close()
        if reader:
            reader.close()
        mtx.terminate()
        mtx.wait(timeout=8)
        for server in (auth,api):
            server.shutdown()
            server.server_close()


if __name__=="__main__":
    file=Path(sys.argv[1]).resolve()
    binary=Path(sys.argv[2]).resolve()
    check(hashlib.sha256(file.read_bytes()).hexdigest()==sys.argv[3],"ZIP mismatch")
    with tempfile.TemporaryDirectory() as d:
        with zipfile.ZipFile(file) as zipfile_:
            zipfile_.extractall(d)
        root=Path(d)/"Afterglow"
        os.chdir(root)
        sys.path.insert(0,str(root))
        main(root,binary)
