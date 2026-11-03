"""Copy a built episode to a plain static directory that any web server can host.

Only what the page uses goes out: the viewer, episode.json, full.mp4 and the media files
episode.json references. Features, subtitle sources and orphaned media from earlier
segmentations stay behind. Viewer files get content-hash query strings so a caching proxy
never serves a stale viewer against a new episode.json.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

VIEWER = Path(__file__).parent / "viewer"
MEDIA_DIRS = ("p", "c", "s")


def referenced_media(ep: dict) -> set[str]:
    refs: set[str] = set()
    tiles = [t for b in ep["beats"] for t in b["tiles"]] + ep["shots"]
    for t in tiles:
        for k in ("poster", "clip", "sheet"):
            if t.get(k):
                refs.add(t[k])
    return refs


def _short_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:10]


def _copy_if_changed(src: Path, dst: Path) -> bool:
    if dst.exists() and dst.stat().st_size == src.stat().st_size:
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part")
    shutil.copyfile(src, tmp)
    tmp.replace(dst)
    return True


def export(src: Path, dest: Path, noindex: bool = True) -> dict:
    ep_path = src / "episode.json"
    if not ep_path.exists():
        raise SystemExit(f"{src} is not a built episode (no episode.json)")
    if dest.exists() and any(dest.iterdir()) and not (dest / "episode.json").exists():
        raise SystemExit(f"{dest} is non-empty and not an exported episode; refusing")
    ep = json.loads(ep_path.read_text())
    refs = referenced_media(ep)
    missing = sorted(r for r in refs if not (src / r).exists())
    if missing:
        raise SystemExit(
            f"{len(missing)} referenced media files missing, e.g. {missing[0]}"
        )
    dest.mkdir(parents=True, exist_ok=True)

    copied = 0
    for rel in sorted(refs) + [ep["video"]["src"]]:
        copied += _copy_if_changed(src / rel, dest / rel)
    pruned = 0
    for d in MEDIA_DIRS:
        for f in (dest / d).glob("*") if (dest / d).exists() else []:
            if f"{d}/{f.name}" not in refs:
                f.unlink()
                pruned += 1

    shutil.copyfile(VIEWER / "app.js", dest / "app.js")
    shutil.copyfile(VIEWER / "style.css", dest / "style.css")
    html = (VIEWER / "index.html").read_text()
    for name in ("app.js", "style.css"):
        html = html.replace(f'"{name}"', f'"{name}?v={_short_hash(VIEWER / name)}"', 1)
    if noindex:
        html = html.replace(
            '<meta charset="utf-8">',
            '<meta charset="utf-8">\n<meta name="robots" content="noindex, nofollow">',
            1,
        )
    (dest / "index.html").write_text(html)
    # episode.json last, so a half-finished export never points at media that isn't there yet
    shutil.copyfile(ep_path, dest / "episode.json")
    size = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file())
    return {
        "files": len(refs) + 6,
        "copied": copied,
        "pruned": pruned,
        "mb": round(size / 1e6, 1),
    }
