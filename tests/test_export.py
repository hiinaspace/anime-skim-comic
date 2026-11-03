import json
from pathlib import Path

import pytest

from anime_skim_comic.export import export

OUT = Path(__file__).parent.parent / "out" / "knk01"
pytestmark = pytest.mark.skipif(
    not (OUT / "episode.json").exists(), reason="no built episode"
)


def test_export_copies_only_referenced_media_and_marks_noindex(tmp_path):
    dest = tmp_path / "knk01"
    (dest / "p").mkdir(parents=True)
    (dest / "episode.json").write_text("{}")
    (dest / "p" / "stale.webp").write_bytes(b"x")
    res = export(OUT, dest)
    assert res["pruned"] == 1 and not (dest / "p" / "stale.webp").exists()
    ep = json.loads((dest / "episode.json").read_text())
    for b in ep["beats"]:
        for t in b["tiles"]:
            assert (dest / t["poster"]).exists() and (dest / t["clip"]).exists()
    assert not (dest / "features.npz").exists() and not (dest / "subs.ass").exists()
    html = (dest / "index.html").read_text()
    assert 'name="robots" content="noindex' in html
    assert '"app.js?v=' in html and '"style.css?v=' in html
    assert export(OUT, dest)["copied"] == 0  # second run copies nothing


def test_export_refuses_a_foreign_directory(tmp_path):
    (tmp_path / "something.txt").write_text("not ours")
    with pytest.raises(SystemExit):
        export(OUT, tmp_path)
