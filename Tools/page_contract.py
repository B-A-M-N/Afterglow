"""Exercise the native adapter's literal Javascript on the extracted HTML document."""
import ast
import base64
import hashlib
from pathlib import Path
import re
import sys
import tempfile
import zipfile
from playwright.sync_api import sync_playwright


def main(file,digest):
    if hashlib.sha256(file.read_bytes()).hexdigest()!=digest:
        raise SystemExit("unexpected package")
    path=Path(__file__).resolve().parents[1]/"Overlay/src/win/CefPlayer.cpp"
    expr=re.search(r'if \(!execute\("([^"]+)"\)\)',path.read_text()).group(1)
    with tempfile.TemporaryDirectory() as temp, sync_playwright() as pw:
        with zipfile.ZipFile(file) as z:
            pagefile=Path(z.extract("Afterglow/Afterglow.html",temp))
        browser=pw.chromium.launch(headless=True,channel="chromium",chromium_sandbox=True,
                args=["--autoplay-policy=no-user-gesture-required","--mute-audio"])
        def until(code):
            for _ in range(80):
                if tab.evaluate(code):
                    return
                tab.wait_for_timeout(100)
            raise AssertionError(code+" "+str(tab.evaluate("[v.error?.code, v.currentTime, pos, v.textTracks.length, document.getElementById('msg').textContent]")))
        try:
            tab=browser.new_page()
            tab.route("https://**/*",lambda r:r.abort())
            tab.goto(pagefile.as_uri())
            folder=pagefile.parent/"Media"
            folder.mkdir()
            clip=folder/"Picture #1 (test).webm"
            clip.write_bytes(base64.b64decode(tab.locator("#calibration").text_content().strip()))
            captions=folder/"test.vtt"
            captions.write_text("WEBVTT\n\n00:00.000 --> 00:04.000\nScreen test\n")
            with tab.expect_file_chooser(timeout=5000) as box:
                tab.evaluate(expr)
                tab.keyboard.press("Space")
            box.value.set_files(str(clip))
            until("v.currentTime>0 && !v.hidden && pos===0 && q[0].local")
            with tab.expect_file_chooser(timeout=5000) as box:
                tab.locator("#subs").click(timeout=4000)
            box.value.set_files(str(captions))
            until("v.textTracks.length===1 && v.textTracks[0].mode==='showing' && v.textTracks[0].cues?.length===1")
            tab.evaluate("say('Selected video')")
            if tab.locator("#msg").inner_text()!="Selected video":
                raise AssertionError("status failed")
            print("PASS packaged player and overlay commands for queue, playback, captions and status")
        finally:
            browser.close()


if __name__=="__main__":
    main(Path(sys.argv[1]),sys.argv[2])
