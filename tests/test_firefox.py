"""Playback and search checks in real Firefox (Selenium + geckodriver, fresh temp profile).

Round 1 only ever ran Chromium, which is how the Firefox start-up and hover problems got
through. Skipped when no Firefox/geckodriver or no built episode is available. Set ASC_OUT to
test another build. Everything is measured, not assumed: "playing" means the decoded-frame
counter advanced, not that play() resolved.
"""

import os
import threading
import time
from pathlib import Path

import ffx
import pytest
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.keys import Keys

from anime_skim_comic.server import make_server

OUT = Path(os.environ.get("ASC_OUT", Path(__file__).parent.parent / "out" / "knk01"))
b, g = ffx.firefox_paths()
pytestmark = pytest.mark.skipif(
    not (OUT / "episode.json").exists() or not (b and g and os.path.exists(b)),
    reason="no built episode or no Firefox/geckodriver",
)


@pytest.fixture(scope="module")
def base():
    srv = make_server(OUT, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/"
    srv.shutdown()


@pytest.fixture(scope="module")
def ff():
    d = ffx.start(1400, 900)
    yield d
    d.quit()


def park(d):
    """Pointer onto the top bar, away from any tile."""
    ActionChains(d).move_to_element(d.find_element("id", "bar")).perform()


def load(d, base, query=""):
    d.get(base + query)
    d.execute_script("return 0")
    for _ in range(100):
        if d.execute_script("return !!(window.__asc && window.__asc.ready)"):
            break
        time.sleep(0.1)
    # park the pointer so a previous test's hover does not leak in
    park(d)


TILES = """return [...document.querySelectorAll('.tile')].map((f, i) => {
  const v = f.querySelector('video'), r = f.getBoundingClientRect();
  return {i, top: Math.round(r.top), left: Math.round(r.left),
    vis: r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth,
    has: !!v, fr: v ? v.getVideoPlaybackQuality().totalVideoFrames : -1}})"""


def playing(d, window=0.7):
    """(indexes of tiles whose video decoded new frames, tile snapshot)."""
    a = d.execute_script(TILES)
    time.sleep(window)
    b = d.execute_script(TILES)
    return {
        y["i"] for x, y in zip(a, b, strict=True) if y["has"] and y["fr"] > x["fr"]
    }, b


def wait_playing(d, idx, timeout=3.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = d.execute_script(
            "const v = document.querySelectorAll('.tile')[arguments[0]].querySelector('video');"
            "return v ? v.getVideoPlaybackQuality().totalVideoFrames : -1",
            idx,
        )
        if r > 2:
            return time.time() - t0
        time.sleep(0.03)
    return None


def test_h264_decodes_in_this_firefox(ff, base):
    load(ff, base)
    assert ff.execute_script(
        "return document.createElement('video').canPlayType('video/mp4; codecs=\"avc1.640015\"')"
    )
    p, _ = playing(ff, 1.0)
    assert p, "no tile decoded any frame"
    w = ff.execute_script("return document.querySelector('.tile video').videoWidth")
    assert w > 0


def test_focus_row_plays_at_load_without_scrolling(ff, base):
    load(ff, base, "?layout=flow")
    time.sleep(1.5)
    p, _snap = playing(ff)
    focus = ff.execute_script(
        "return [...document.querySelectorAll('.in-focus .tile')].map(f => [...document.querySelectorAll('.tile')].indexOf(f))"
    )
    assert focus and set(focus) <= p, (focus, p)
    assert ff.execute_script("return window.__asc.stats.playRejected") == 0


def test_centre_row_fully_plays_after_scrolling(ff, base):
    load(ff, base, "?layout=flow")
    bad = []
    for y in (2000, 5000, 8000, 11000, 14000, 17000, 20000):
        ff.execute_script(f"scrollTo(0, {y})")
        time.sleep(2.0)
        row = ff.execute_script(
            "return [...document.querySelectorAll('.in-focus .tile')].map(f => [...document.querySelectorAll('.tile')].indexOf(f))"
        )
        p, snap = playing(ff)
        want = [i for i in row if snap[i]["vis"]]
        if want and not set(want) <= p:
            bad.append((y, want, sorted(p)))
    assert not bad, bad


def test_hover_starts_tile_promptly_and_cap_holds(ff, base):
    load(ff, base, "?layout=flow")
    ff.execute_script("scrollTo(0, 6000)")
    time.sleep(2.5)
    p, snap = playing(ff)
    cands = [t for t in snap if t["vis"] and t["i"] not in p and 120 < t["top"] < 800]
    assert cands
    tiles = ff.find_elements("css selector", ".tile")
    lat = []
    for t in cands[:4]:
        ActionChains(ff).move_to_element(tiles[t["i"]]).perform()
        lat.append(wait_playing(ff, t["i"]))
        assert ff.execute_script(
            "return window.__asc.liveVideos()"
        ) <= ff.execute_script("return window.__asc.VIDEO_CAP")
    assert all(x is not None and x < 1.5 for x in lat), lat


def test_play_hover_mode_plays_only_the_hovered_tile(ff, base):
    load(ff, base, "?layout=flow&play=hover")
    time.sleep(1.5)
    assert ff.execute_script("return window.__asc.liveVideos()") == 0
    tile = ff.find_elements("css selector", ".tile")[1]
    ActionChains(ff).move_to_element(tile).perform()
    assert wait_playing(ff, 1) is not None
    assert ff.execute_script("return window.__asc.liveVideos()") == 1


def test_hover_wins_when_play_is_all_and_cap_is_full(ff, base):
    load(ff, base, "?layout=flow&play=all")
    ff.execute_script("scrollTo(0, 3000)")
    time.sleep(2)
    assert ff.execute_script("return window.__asc.liveVideos()") == 8
    p, snap = playing(ff)
    cands = [t for t in snap if t["vis"] and t["i"] not in p and 120 < t["top"] < 800]
    tiles = ff.find_elements("css selector", ".tile")
    ActionChains(ff).move_to_element(tiles[cands[0]["i"]]).perform()
    assert wait_playing(ff, cands[0]["i"]) is not None
    assert ff.execute_script("return window.__asc.liveVideos()") <= 8


def test_zoetrope_cells_have_posters_and_focus_row_plays(ff, base):
    load(ff, base, "?layout=zoetrope")
    time.sleep(2.5)
    imgs = ff.execute_script(
        "return [...document.querySelectorAll('.zcell img.poster')].filter(i => i.getBoundingClientRect().top < innerHeight).map(i => i.naturalWidth)"
    )
    assert imgs and all(w > 0 for w in imgs)
    p, _snap = playing(ff)
    assert len(p) >= 1
    assert ff.execute_script("return window.__asc.liveVideos()") <= 8


def test_autoplay_block_is_counted_shown_and_recovers_on_click():
    d = ffx.start(1400, 900, prefs={"media.autoplay.default": 5})
    srv = make_server(OUT, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        load(d, f"http://127.0.0.1:{srv.server_address[1]}/", "?layout=flow")
        time.sleep(1.5)
        st = d.execute_script("return window.__asc.stats")
        assert st["playRejected"] > 0 and "NotAllowed" in st["lastReject"]
        assert d.execute_script("return !document.querySelector('#notice').hidden")
        p, _ = playing(d)
        assert not p
        ActionChains(d).click(d.find_element("tag name", "body")).perform()
        time.sleep(1.5)
        p, _ = playing(d)
        assert p, "videos did not start after a user gesture"
    finally:
        d.quit()
        srv.shutdown()


# ------------------------------------------------------------------ search
def search_for(d, text):
    ActionChains(d).send_keys("/").pause(0.2).send_keys(text).perform()
    time.sleep(0.5)


def test_slash_focuses_search_and_ctrl_f_is_not_intercepted(ff, base):
    load(ff, base, "?layout=flow")
    ff.execute_script(
        "window.__ctrlf = null; addEventListener('keydown', e => { if (e.ctrlKey && e.key === 'f') window.__ctrlf = e.defaultPrevented })"
    )
    ActionChains(ff).key_down(Keys.CONTROL).send_keys("f").key_up(
        Keys.CONTROL
    ).perform()
    assert ff.execute_script("return window.__ctrlf") is False
    assert ff.execute_script("return document.activeElement.id") != "q"
    ActionChains(ff).send_keys("/").perform()
    assert ff.execute_script("return document.activeElement.id") == "q"


def test_search_results_hover_plays_enter_jumps_and_esc_closes(ff, base):
    load(ff, base, "?layout=flow")
    search_for(ff, "glasses")
    n = ff.execute_script("return window.__asc.S.hits.length")
    assert n > 1
    assert ff.execute_script("return document.querySelectorAll('.hit').length") == n
    assert ff.execute_script(
        "return document.querySelector('.hit .match mark') !== null"
    )
    assert "match" in ff.find_element("id", "hitcount").text
    # hover a result: its thumbnail plays
    thumb = ff.find_elements("css selector", ".hit .tile")[0]
    ActionChains(ff).move_to_element(thumb).perform()
    t0 = time.time()
    while time.time() - t0 < 3:
        if ff.execute_script(
            "const v = document.querySelector('.hit video'); return !!v && v.getVideoPlaybackQuality().totalVideoFrames > 2"
        ):
            break
        time.sleep(0.05)
    else:
        pytest.fail("hovering a result did not play its thumbnail")
    park(ff)
    # Enter and arrows jump the main view and leave the panel open
    y0 = ff.execute_script("return scrollY")
    ActionChains(ff).send_keys(Keys.ENTER).perform()
    time.sleep(0.6)
    h1 = ff.execute_script("return location.hash")
    y1 = ff.execute_script("return scrollY")
    assert h1.startswith("#e") and y1 != y0
    ActionChains(ff).send_keys(Keys.ARROW_DOWN).perform()
    time.sleep(0.6)
    assert ff.execute_script("return location.hash") != h1
    assert ff.execute_script("return window.__asc.S.sel") == 1
    assert ff.execute_script("return !!document.querySelector('.flash')")
    assert ff.execute_script("return !document.querySelector('#results').hidden")
    # the jumped-to event is the one the panel selected, and it is on screen
    on = ff.execute_script(
        "const e = window.__asc.S.hits[window.__asc.S.sel];"
        "const p = document.querySelector(`#app [data-eid='${e.id}']`).getBoundingClientRect();"
        "return p.top >= 0 && p.bottom <= innerHeight"
    )
    assert on
    ActionChains(ff).send_keys(Keys.ESCAPE).perform()
    assert ff.execute_script("return document.querySelector('#results').hidden")


def test_query_param_restores_search_and_hash_restores_position(ff, base):
    load(ff, base, "?layout=beats&q=%22Literary%20Club%22")
    n = ff.execute_script("return window.__asc.S.hits.length")
    assert n >= 1
    assert (
        ff.execute_script("return document.querySelector('#q').value")
        == '"Literary Club"'
    )
    eid = ff.execute_script("return window.__asc.S.hits[0].id")
    load(ff, base, f"?layout=beats#e{eid}")
    time.sleep(0.8)
    assert ff.execute_script("return scrollY") > 1000


def test_search_matches_folded_text_and_all_words(ff, base):
    load(ff, base, "?layout=log")
    ff.execute_script("window.__asc.runSearch('SUICIDE')")
    a = ff.execute_script("return window.__asc.S.hits.length")
    ff.execute_script("window.__asc.runSearch('suicide attempting')")
    b = ff.execute_script("return window.__asc.S.hits.length")
    ff.execute_script("window.__asc.runSearch('\"attempting to commit\"')")
    c = ff.execute_script("return window.__asc.S.hits.length")
    ff.execute_script("window.__asc.runSearch('\"commit attempting\"')")
    d = ff.execute_script("return window.__asc.S.hits.length")
    assert a >= b >= 1 and c >= 1 and d == 0


def test_jump_into_collapsed_op_opens_it(ff, base):
    load(ff, base, "?layout=flow")
    song = ff.execute_script(
        "return window.__asc.EP.events.find(e => e.kind === 'song') || null"
    )
    if not song:
        pytest.skip("episode has no song events")
    assert ff.execute_script("return document.querySelector('.songwrap').hidden")
    ff.execute_script(
        "window.__asc.jumpToEvent(window.__asc.EP.events[arguments[0]])", song["id"]
    )
    time.sleep(0.5)
    assert not ff.execute_script("return document.querySelector('.songwrap').hidden")


def test_hover_sound_follows_the_hovered_clip_and_wraps_with_it(ff, base):
    load(ff, base, "?layout=flow&play=hover")
    ff.find_element("id", "sound").click()  # the click is the gesture that allows audio
    assert "sound=on" in ff.current_url
    tile = ff.find_elements("css selector", ".tile")[1]
    ActionChains(ff).move_to_element(tile).perform()
    assert wait_playing(ff, 1) is not None
    samples = []
    for _ in range(14):
        samples.append(ff.execute_script("return window.__asc.sound()"))
        time.sleep(0.4)
    live = [s for s in samples if s["clock"] is not None]
    assert live and not any(s["paused"] for s in samples)
    # audio stays within a quarter second of the clip's own position
    assert all(abs(s["t"] - s["clock"]) < 0.25 for s in live), live
    park(ff)
    time.sleep(0.3)
    assert ff.execute_script("return window.__asc.sound()")["paused"]
