"""Build episode.json (the viewer's only data file) from a segmentation."""

from __future__ import annotations

from dataclasses import asdict

from . import media
from .config import Config
from .segment import Segmentation
from .summary import check_invariants, summarize


def build(
    seg: Segmentation,
    cfg: Config,
    *,
    title: str,
    src_id: str,
    duration: float,
    size: tuple[int, int],
    chapters: list[dict],
    ranges: list[tuple[float, float, str]],
    subtitle: dict | None = None,
) -> dict:
    shot_beat = {s: i for i, b in enumerate(seg.beats) for s in b.shots}
    beats = []
    for i, b in enumerate(seg.beats):
        tiles = []
        for t in b.tiles:
            urls = media.tile_urls(t.start, t.end, t.poster, src_id, cfg)
            tiles.append(
                {
                    "start": round(t.start, 3),
                    "end": round(t.end, 3),
                    "poster_t": t.poster,
                    "angle": t.angle,
                    "size": t.size,
                    "origin": t.origin,
                    "shots": t.shots,
                    **urls,
                }
            )
        beats.append(
            {
                "id": i,
                "start": round(b.start, 3),
                "end": round(b.end, 3),
                "kind": b.kind,
                "section": b.section,
                "shots": b.shots,
                "events": sorted(b.lines + b.signs + b.songs),
                "tiles": tiles,
            }
        )
    shots = []
    for s in seg.shots:
        end = min(s.end, s.start + cfg.tile_max_s)
        poster = round(s.start + (end - s.start) / 2, 3)
        shots.append(
            {
                "id": s.id,
                "start": round(s.start, 3),
                "end": round(s.end, 3),
                "angle": s.angle,
                "beat": shot_beat[s.id],
                "clip_end": round(end, 3),
                "poster_t": poster,
                **media.tile_urls(s.start, end, poster, src_id, cfg),
            }
        )
    return {
        "version": 1,
        "title": title,
        "subtitle": subtitle,
        "duration": round(duration, 3),
        "video": {"src": "full.mp4", "w": size[0], "h": size[1]},
        "motion": {"width": cfg.motion_width, "flip_fps": cfg.flip_fps},
        "zoetrope_segment": cfg.zoetrope_segment_s,
        "chapters": [
            {
                "title": (c.get("tags", {}).get("title") or ""),
                "start": float(c["start_time"]),
                "end": float(c["end_time"]),
            }
            for c in chapters
        ],
        "sections": [{"name": n.lower(), "start": a, "end": b} for a, b, n in ranges],
        "events": [e.as_dict() | {"id": i} for i, e in enumerate(seg.events)],
        "shots": shots,
        "beats": beats,
        "params": asdict(cfg),
        "stats": summarize(seg, duration),
        "invariants": check_invariants(seg, duration),
    }


def tiles_needing_media(ep: dict) -> list[dict]:
    """Beat tiles and per-shot log tiles, as dicts for media.ensure_tiles."""
    out = []
    for b in ep["beats"]:
        for t in b["tiles"]:
            out.append(
                {
                    "start": t["start"],
                    "end": t["end"],
                    "poster": t["poster_t"],
                    "urls": {k: t[k] for k in ("poster", "clip", "sheet", "frames")},
                }
            )
    for s in ep["shots"]:
        out.append(
            {
                "start": s["start"],
                "end": s["clip_end"],
                "poster": s["poster_t"],
                "urls": {k: s[k] for k in ("poster", "clip", "sheet", "frames")},
            }
        )
    return out
