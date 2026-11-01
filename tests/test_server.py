"""Serving one episode or a root of several, with Range support and cache headers."""

import json
import threading
import urllib.error
import urllib.request

import pytest

from anime_skim_comic.server import make_server


def make_episode(d, title):
    d.mkdir()
    (d / "episode.json").write_text(
        json.dumps({"title": title, "duration": 600, "stats": {"beats": 3, "tiles": 5}})
    )
    (d / "full.mp4").write_bytes(bytes(range(256)) * 4)
    (d / "c").mkdir()
    (d / "c" / "x.mp4").write_bytes(b"clip" * 10)


@pytest.fixture
def served(tmp_path):
    make_episode(tmp_path / "ep one", "Episode <One>")
    make_episode(tmp_path / "ep2", "Episode Two")
    srv = make_server(tmp_path, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", tmp_path
    srv.shutdown()


def get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    return urllib.request.urlopen(req)


def test_index_lists_episodes_escaped(served):
    base, _ = served
    body = get(base + "/").read().decode()
    assert 'href="ep%20one/"' in body and 'href="ep2/"' in body
    assert "Episode &lt;One&gt;" in body and "<One>" not in body


def test_slug_redirects_and_serves_viewer_and_json_under_prefix(served):
    base, _ = served
    r = get(base + "/ep2/")
    assert b"app.js" in r.read()
    assert json.load(get(base + "/ep2/episode.json"))["title"] == "Episode Two"
    r = get(base + "/ep2")  # urllib follows the 301
    assert r.url.endswith("/ep2/")
    assert b"function" in get(base + "/ep2/app.js").read()


def test_range_and_cache_headers_under_prefix(served):
    base, _ = served
    r = get(base + "/ep2/full.mp4", {"Range": "bytes=10-19"})
    assert r.status == 206 and len(r.read()) == 10
    assert "Cache-Control" not in get(base + "/ep2/c/x.mp4").headers
    assert "Cache-Control" not in get(base + "/ep2/full.mp4").headers
    assert get(base + "/ep2/episode.json").headers["Cache-Control"] == "no-cache"
    assert get(base + "/ep2/app.js").headers["Cache-Control"] == "no-cache"


def test_no_escape_from_root(served):
    base, _ = served
    for path in ("/ep2/../../etc/passwd", "/..%2f..%2fetc/passwd"):
        with pytest.raises(urllib.error.HTTPError):
            get(base + path)


def test_single_episode_root_still_works(tmp_path):
    make_episode(tmp_path / "e", "Solo")
    srv = make_server(tmp_path / "e", "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        assert b"app.js" in get(base + "/").read()
        assert json.load(get(base + "/episode.json"))["title"] == "Solo"
        assert "Cache-Control" not in get(base + "/c/x.mp4").headers
    finally:
        srv.shutdown()
