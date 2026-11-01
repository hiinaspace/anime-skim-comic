"""Summary statistics and invariant checks over a segmentation."""

from __future__ import annotations

import collections
import itertools

import numpy as np

from .segment import Segmentation


def check_invariants(seg: Segmentation, duration: float) -> dict[str, str]:
    """Return {name: 'ok' or a failure message}."""
    res: dict[str, str] = {}
    beats, shots = seg.beats, seg.shots

    # beats contiguous and cover the whole episode
    problems = []
    if abs(beats[0].start) > 1e-6:
        problems.append(f"first beat starts at {beats[0].start}")
    if abs(beats[-1].end - duration) > 1e-3:
        problems.append(f"last beat ends at {beats[-1].end}, duration {duration}")
    for a, b in itertools.pairwise(beats):
        if abs(a.end - b.start) > 1e-6:
            problems.append(f"gap/overlap at {a.end}->{b.start}")
    res["beats_contiguous"] = "; ".join(problems[:3]) or "ok"

    # every shot is in exactly one beat and covered by exactly one tile of it
    seen = collections.Counter(s for b in beats for s in b.shots)
    bad = [s.id for s in shots if seen[s.id] != 1]
    covered = collections.Counter(s for b in beats for t in b.tiles for s in t.shots)
    unc = [s.id for s in shots if covered[s.id] < 1]
    tile_bad = [s for b in beats for t in b.tiles for s in t.shots if s not in b.shots]
    msg = []
    if bad:
        msg.append(f"shots not in exactly one beat: {bad[:5]}")
    if unc:
        msg.append(f"shots not covered by any tile: {unc[:5]}")
    if tile_bad:
        msg.append(f"tile covers shot outside its beat: {tile_bad[:5]}")
    res["shots_covered"] = "; ".join(msg) or "ok"

    # tile ranges are sane and inside the beat
    msg = [
        f"tile {t.start}-{t.end} outside beat {b.start}-{b.end}"
        for b in beats
        for t in b.tiles
        if t.start < b.start - 1e-6 or t.end > b.end + 1e-6 or t.end <= t.start
    ]
    res["tiles_in_beats"] = "; ".join(msg[:3]) or "ok"

    # every dialogue line in exactly one beat
    cnt = collections.Counter(i for b in beats for i in b.lines)
    dlg = [i for i, e in enumerate(seg.events) if e.kind == "dialogue"]
    miss = [i for i in dlg if cnt[i] != 1]
    res["dialogue_once"] = (
        f"lines not in exactly one beat: {miss[:5]}" if miss else "ok"
    )
    return res


def summarize(seg: Segmentation, duration: float) -> dict:
    beats = seg.beats
    tiles_per = collections.Counter(len(b.tiles) for b in beats)
    kinds = collections.Counter(b.kind for b in beats)
    silent = [
        s.id
        for s in seg.shots
        if not any(
            e.kind == "dialogue" and min(e.end, s.end) - max(e.start, s.start) > 0
            for e in seg.events
        )
    ]
    novelty = sum(1 for b in beats for t in b.tiles if t.origin == "novelty")
    shots_per = np.array([len(b.shots) for b in beats])
    return {
        "shots": len(seg.shots),
        "beats": len(beats),
        "beat_kinds": dict(kinds),
        "tiles": sum(len(b.tiles) for b in beats),
        "tiles_per_beat": dict(sorted(tiles_per.items())),
        "median_shots_per_beat": float(np.median(shots_per)),
        "exchange_beats": kinds.get("exchange", 0),
        "dialogue_cross_merges": seg.stats["dialogue_merges"],
        "novelty_tiles": novelty,
        "silent_shots": len(silent),
        "dialogue_lines": sum(1 for e in seg.events if e.kind == "dialogue"),
        "signs": sum(1 for e in seg.events if e.kind == "sign"),
        "duration": duration,
    }
