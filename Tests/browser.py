"""Playwright regression checks for the actual standalone player. No live media or accounts."""
from pathlib import Path
import base64
import os
from playwright.sync_api import sync_playwright

player = Path(__file__).resolve().parents[1] / "Afterglow.html"
with sync_playwright() as pl:
    b = pl.chromium.launch(executable_path=os.environ.get("AFTERGLOW_CHROMIUM") or None, headless=True)
    p = b.new_page()
    p.set_default_timeout(5000)
    errors, requests = [], []
    def wait_until(expression):
        for _ in range(80):
            if p.evaluate(expression):
                return
            p.wait_for_timeout(75)
        raise AssertionError((expression, errors))
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.on("request", lambda r: requests.append(r.url[:48]) if r.url.startswith(("http:", "https:", "ws:", "wss:")) else None)
    p.route("**/*", lambda route: route.abort() if route.request.url.startswith("http") else route.continue_())
    p.goto(player.as_uri())
    p.evaluate("document.fonts.ready")
    for large in [False, True]:
        if large:
            p.click("#settings")
            p.check("#roomy")
            p.uncheck("#art")
            p.uncheck("#auto")
            p.click("#settingsDone")
            assert p.locator("body.bigUI.noArt").count()
        for w in [1440, 1280, 1024, 768, 390, 360]:
            p.set_viewport_size({"width":w, "height":840})
            assert p.evaluate("document.documentElement.scrollWidth <= innerWidth"), (w,large)
            p.click("#browseHero")
            assert p.locator("#cards article").count()==4
            assert p.evaluate("sources.scrollWidth<=sources.clientWidth+1"), ("browse",w,large)
            p.click("#done")
    p.set_viewport_size({"width":1280,"height":840})
    p.click("#test")
    wait_until("document.querySelector('video').currentTime > .1")
    p.click("#focusMode")
    assert not p.is_visible("aside")
    p.keyboard.press("Escape")
    assert p.is_visible("aside")
    p.keyboard.press("t")
    assert not p.is_visible("aside")
    p.keyboard.press("t")
    p.set_input_files("#captions",dict(name="demo.vtt",mimeType="text/vtt",buffer=b"WEBVTT\n\n00:00:00.000 --> 00:00:07.500\nCaption\n"))
    wait_until("document.querySelector('track')?.readyState===2")
    data = base64.b64decode(p.text_content("#calibration"))
    p.set_input_files("#files",dict(name="night.webm",mimeType="video/webm",buffer=data))
    assert p.inner_text("#count")=="2"
    p.dispatch_event("video","ended")
    assert p.inner_text("#now")!="night.webm"
    p.click("#settings")
    p.check("#auto")
    p.uncheck("#roomy")
    p.click("#settingsDone")
    p.dispatch_event("video","ended")
    assert p.inner_text("#now")=="night.webm"
    p.click('[aria-label="Move up night.webm"]')
    assert p.inner_text("#now")=="night.webm" and p.is_disabled("#prev")
    p.keyboard.press("Alt+ArrowDown")
    assert p.is_disabled("#next") and p.inner_text("#now")=="night.webm"
    p.click('[aria-label="Remove night.webm"]')
    p.fill("#url","https://example.org/stream.webm")
    assert p.inner_text("#urlAction")=="Add to queue"
    p.click("#linkOpts")
    assert p.inner_text("#linkHint")=="example.org"
    p.click("#optionsDone")
    p.click("#smart")
    assert p.inner_text("#count")=="2"
    p.fill("#url","https://example.org/watch")
    assert p.inner_text("#urlAction")=="Open site"
    p.click("#smart")
    p.click("#stay")
    p.click("#clear")
    assert p.is_visible("#idle") and p.is_visible("#empty")
    p.fill("#url","https://example.org/list.m3u")
    p.click("#smart")
    assert p.input_value("#remote").endswith("list.m3u")
    p.click("#done")
    # A provider-shaped address is not a special route. It gets no pane, no
    # automatic submission and no request of its own: just the ordinary link
    # decision every other address gets.
    p.fill("#url","https://streaming.example.org/watch/demo"); p.wait_for_timeout(60)
    assert p.inner_text("#urlAction")=="Open site"
    assert not p.evaluate("document.getElementById('sources').open")
    assert not p.evaluate("document.getElementById('options').open")
    assert p.inner_text("#count")=="0"
    # Cast help explains the deliberate actions; it generates no results and
    # performs no search.
    p.click("#external"); p.click("#cast")
    assert p.is_visible("#castPane")
    assert "Play" in p.inner_text("#castPane") and "Watch cast" not in p.inner_text("#castPane")
    assert p.locator("#cards article").count()==0
    p.click("#done")
    p.click("#saved")
    p.fill("#label","Night")
    p.fill("#address","https://example.org/night.mp4")
    p.press("#address","Enter")
    p.click("#done")
    assert p.inner_text("#badge")=="1"
    # No third-party search-by-rank path exists: a query field is gone, and
    # nothing is fetched to build a result list.
    assert p.locator("#query").count()==0
    assert p.locator("#generate").count()==0
    assert p.locator("#partnersPane").count()==0
    assert p.locator("#find").count()==0
    # The address field shows a visible focus ring when reached by keyboard.
    p.click("body")
    for _ in range(12):
        p.keyboard.press("Tab")
        if p.evaluate("document.activeElement.id")=="url": break
    assert p.evaluate("document.activeElement.id")=="url"
    assert p.evaluate("getComputedStyle(document.getElementById('url')).outlineStyle")!="none"
    # Keyboard activation and removal keep focus inside the queue.
    p.fill("#url","https://example.org/a.mp4"); p.click("#smart")
    p.fill("#url","https://example.org/b.mp4"); p.click("#smart")
    assert p.inner_text("#count")=="2"
    p.focus(".item .play"); p.keyboard.press("Enter")
    assert p.evaluate("document.activeElement.classList.contains('play')")
    p.focus('[aria-label="Remove b.mp4"]'); p.keyboard.press("Enter")
    assert p.inner_text("#count")=="1" and p.evaluate("document.activeElement.closest('#list')!==null")
    p.click("#clear")
    # The error state names no control that is not present and swaps the folder icon for retry.
    p.evaluate("q.push({name:'bad.mp4',src:'https://example.org/bad.mp4',local:false});load(q.length-1)")
    for _ in range(40):
        if p.inner_text("#eyebrow")=="Playback unavailable": break
        p.wait_for_timeout(100)
    assert p.inner_text("#eyebrow")=="Playback unavailable"
    assert "Open site" not in p.inner_text("#hint")
    assert p.get_attribute("#fileGlyph path","d").startswith("M20 12")
    p.click("#clear")
    # Quick launch now signals new-tab opening with external-link glyphs.
    assert "new tab" in p.inner_text(".launch .sub")
    assert p.locator(".launch .sub .g-external").count()==1
    # Drag and drop adds a local file to the queue.
    p.evaluate("""(() => {
      const f=new File([new Uint8Array([0x1a,0x45,0xdf,0xa3])],'drop.webm',{type:'video/webm'});
      const dt=new DataTransfer();dt.items.add(f);
      document.dispatchEvent(new DragEvent('drop',{dataTransfer:dt,bubbles:true,cancelable:true}));
    })()""")
    assert p.inner_text("#count")=="1" and p.inner_text("#now")=="drop.webm"
    p.click("#clear")
    # Plain HTTP and credentialed links are refused with guidance.
    p.fill("#url","http://example.org/video.mp4"); p.click("#smart")
    assert "HTTPS" in p.inner_text("#msg")
    p.fill("#url","https://user:pw@example.org/video.mp4"); p.click("#smart")
    assert "HTTPS" in p.inner_text("#msg")
    # A signed link can be queued locally but never copied for sharing.
    p.fill("#url","https://example.org/video.mp4?token=abc123"); p.click("#smart")
    assert p.inner_text("#count")=="1"
    p.click("#copy")
    assert "Check the address" in p.inner_text("#msg")
    p.click("#clear")
    # Copy fallback selects the public link when the clipboard is unavailable.
    p.fill("#url","https://example.org/public.mp4"); p.click("#smart")
    p.evaluate("(() => { navigator.clipboard.writeText=()=>Promise.reject(new Error('denied')); })()")
    p.click("#copy")
    assert p.input_value("#url")=="https://example.org/public.mp4" and "Ctrl+C" in p.inner_text("#msg")
    p.click("#clear")
    # Quick launch opens a new tab and preserves the queue and player tab.
    p.evaluate("q.push({name:'x.mp4',src:'https://example.org/x.mp4',local:false});render()")
    with p.expect_popup(timeout=5000) as popup_box:
        p.locator("#sites a").first.click()
    popup = popup_box.value
    assert "youtube.com" in popup.url
    popup.close()
    p.wait_for_timeout(150)
    assert not p.evaluate("document.getElementById('leave').open")
    assert p.evaluate("q.length")==1 and p.is_visible("#stage") and "file://" in p.url
    # Popup-blocked fallback warns with the destination; Stay keeps queue and player.
    p.evaluate("window.open = () => null")
    p.locator("#sites a").first.click(); p.wait_for_timeout(100)
    assert p.evaluate("document.getElementById('leave').open") and p.inner_text("#dest")=="www.youtube.com"
    p.click("#stay")
    assert not p.evaluate("document.getElementById('leave').open") and p.is_visible("#stage") and p.evaluate("q.length")==1
    p.click("#clear")
    # World list M3U export re-imports with the same entries.
    p.click("#saved")
    p.fill("#label","One"); p.fill("#address","https://example.org/1.mp4"); p.click("#pin")
    p.fill("#label","Two"); p.fill("#address","https://example.org/2.mp4"); p.click("#pin")
    entries=p.evaluate("selected.length")
    with p.expect_download() as dl:
        p.click("#export")
    path=dl.value.path()
    p.click("#browse")
    p.set_input_files("#listfile",path)
    p.wait_for_timeout(500)
    assert p.locator("#cards article").count()==entries and str(entries)+" entries" in p.inner_text("#notice")
    p.click("#done")
    p.click("#help")
    assert p.is_visible("#float")
    p.keyboard.press("Escape")
    # Only the example.org URLs this test deliberately loaded may appear.
    assert not errors and not [r for r in requests if "example.org" not in r], (errors,requests)
    b.close()
print("PASS | layout at six widths x two sizes, WebM playback, VTT, queue, cinema mode, links, world list, search, setup, keyboard focus, error recovery | zero unsolicited network requests")
