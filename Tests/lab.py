"""Offline lab regression: result 50, errors, expiry, invalid selection, simulated submission, gating.
Runs locally with Playwright. No network requests, no accounts, no Unity."""
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright

lab = Path(__file__).resolve().parents[1] / "Afterglow-Lab.html"
with sync_playwright() as pl:
    b = pl.chromium.launch(headless=True)
    p = b.new_page(viewport={"width": 1280, "height": 900})
    p.set_default_timeout(6000)
    errors, requests = [], []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.on("request", lambda r: requests.append(r.url[:60]) if r.url.startswith(("http:", "https:")) else None)
    p.route("**/*", lambda route: route.abort() if route.request.url.startswith("http") else route.continue_())
    p.goto(lab.as_uri())
    p.evaluate("document.fonts.ready")
    t = lambda sel: p.inner_text(sel).strip()

    assert "offline" in t("#badge").lower()
    p.fill("#q", "Night"); p.click("#search"); p.wait_for_timeout(150)
    assert p.locator("#list .item").count() == 5 and t("#page").startswith("1 / 10") and "50 results" in t("#message")
    for _ in range(9):
        p.click("#next")
    assert t("#page") == "10 / 10" and t("#list .item:nth-child(5) i") == "50"

    p.click("#list .item:nth-child(5)"); p.click("#confirm"); p.wait_for_timeout(150)
    assert t("#confirm") == "Simulate Play for room"
    p.click("#confirm"); p.wait_for_timeout(200)
    assert t("#stage") == "1 simulated send" and t("#page") == "Sent to mock player" and p.is_visible("#preview")
    assert p.is_disabled("#confirm")

    p.select_option("#mode", "wrong"); p.wait_for_timeout(150)
    p.click("#list .item:nth-child(1)"); p.click("#confirm"); p.wait_for_timeout(150)
    assert "could not be confirmed" in t("#message") and t("#confirm") == "Check title"
    p.select_option("#mode", "missing"); p.wait_for_timeout(150)
    p.click("#list .item:nth-child(1)"); p.click("#confirm"); p.wait_for_timeout(150)
    assert "did not include a title" in t("#message")
    p.select_option("#mode", "blocked"); p.wait_for_timeout(150)
    assert "403" in t("#message") and t("#page") == "No results"
    p.select_option("#mode", "web"); p.wait_for_timeout(150)
    assert "web page" in t("#message")
    p.select_option("#mode", "empty"); p.wait_for_timeout(150)
    assert "No compatible" in t("#message")

    p.select_option("#mode", "ok"); p.wait_for_timeout(150)
    p.click("#list .item:nth-child(1)"); p.click("#confirm"); p.wait_for_timeout(150)
    p.click("#expire"); p.wait_for_timeout(150)
    assert "expired" in t("#message").lower() and t("#confirm") == "Check title"

    p.click("#cues"); p.wait_for_timeout(150)
    assert "OK" in t("#message")

    p.click("#worlds"); p.wait_for_timeout(100)
    assert p.is_disabled("#outcome1") and p.is_disabled("#outcome2")
    p.select_option("#outcome0", "ok"); p.wait_for_timeout(80)
    assert not p.is_disabled("#outcome1") and p.is_disabled("#outcome2")
    p.select_option("#outcome1", "ok"); p.wait_for_timeout(80)
    assert not p.is_disabled("#outcome2")
    p.select_option("#outcome2", "4"); p.wait_for_timeout(80)
    assert "Stop here" in t("#explain")

    with p.expect_download() as dl:
        p.click("#downloadReport")
    assert dl.value.suggested_filename == "Afterglow-check.txt"
    assert not errors and not requests, (errors, requests)
    b.close()
print("PASS | lab result 50, 403, web page, empty list, wrong title, missing title, expiry, control, gating, report | zero network requests")
