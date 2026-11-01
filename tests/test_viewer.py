"""Playwright checks on a built, served episode. Skipped when out/knk01 is absent.

Set ASC_OUT to check another build. Uses system Chrome when present (H.264 for the
video backend), else Playwright's chromium (flip backend only).
"""

import json
import os
import shutil
import threading
from pathlib import Path

import pytest

from anime_skim_comic.server import make_server

OUT = Path(os.environ.get("ASC_OUT", Path(__file__).parent.parent / "out" / "knk01"))
pytestmark = pytest.mark.skipif(
    not (OUT / "episode.json").exists() or not (OUT / "app.js").exists(),
    reason="no built episode",
)
pw = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def base():
    srv = make_server(OUT, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/"
    srv.shutdown()


@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as p:
        kw = {"channel": "chrome"} if shutil.which("google-chrome") else {}
        b = p.chromium.launch(args=["--disable-gpu"], **kw)
        yield b
        b.close()


@pytest.fixture(scope="module")
def ep():
    return json.loads((OUT / "episode.json").read_text())


def open_page(browser, base, query):
    page = browser.new_page(viewport={"width": 1400, "height": 900})
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(
        "window.__shift=0;new PerformanceObserver(l=>{for(const e of l.getEntries())"
        "if(!e.hadRecentInput)window.__shift+=e.value}).observe({type:'layout-shift',buffered:true})"
    )
    page.goto(base + query)
    page.wait_for_function("window.__asc && window.__asc.ready")
    return page, errors


def test_invariants_in_episode_json(ep):
    assert all(v == "ok" for v in ep["invariants"].values()), ep["invariants"]


def test_every_dialogue_line_findable_and_no_layout_shift(browser, base, ep):
    page, errors = open_page(browser, base, "?layout=beats")
    missing = []
    lines = [e for e in ep["events"] if e["kind"] == "dialogue"]
    for e in lines:
        found = page.evaluate(
            "t => { getSelection().removeAllRanges(); return window.find(t, true, false, true) }",
            e["text"],
        )
        if not found:
            missing.append(e["text"])
        page.evaluate("getSelection().removeAllRanges()")
    page.wait_for_timeout(500)
    shift = page.evaluate("window.__shift")
    assert not missing, f"{len(missing)} of {len(lines)} not found, e.g. {missing[:3]}"
    assert shift < 0.01, f"layout shift {shift}"
    assert not errors, errors


@pytest.mark.parametrize("layout", ["beats", "pages", "log", "zoetrope"])
@pytest.mark.parametrize("motion", ["flip", "video"])
def test_live_video_cap_and_console(browser, base, layout, motion):
    page, errors = open_page(
        browser, base, f"?layout={layout}&play=all&motion={motion}"
    )
    cap = page.evaluate("window.__asc.VIDEO_CAP")
    peak = 0
    height = page.evaluate("document.documentElement.scrollHeight")
    for y in range(0, height, 700):
        page.evaluate(f"window.scrollTo(0,{y})")
        page.wait_for_timeout(60)
        if layout != "zoetrope":
            peak = max(peak, page.evaluate("window.__asc.liveVideos()"))
    assert peak <= cap
    assert not errors, errors


def test_off_has_no_motion(browser, base):
    page, _ = open_page(browser, base, "?layout=beats&play=off&motion=video")
    page.evaluate("window.scrollTo(0, 5000)")
    page.wait_for_timeout(300)
    assert page.evaluate("[__asc.liveVideos(), __asc.liveFlips()]") == [0, 0]


def test_player_opens_and_escape_closes(browser, base):
    page, _ = open_page(browser, base, "?layout=beats")
    page.click(".tile >> nth=1")
    assert page.is_visible("#player")
    page.keyboard.press("Escape")
    assert not page.is_visible("#player")


def test_range_requests(base):
    import urllib.request

    req = urllib.request.Request(base + "full.mp4", headers={"Range": "bytes=10-19"})
    with urllib.request.urlopen(req) as r:
        assert r.status == 206 and len(r.read()) == 10
        assert r.headers["Content-Range"].startswith("bytes 10-19/")
