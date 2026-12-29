"""Segment an episode into beats and tiles from cached features and subtitles.

shots (hard cuts) -> angles -> exchange / montage / single groups -> dialogue-cross
merges -> tiles (one per angle, plus novelty splits). Pure functions over numpy
arrays and plain dataclasses so they can be unit tested with synthetic input.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field

import numpy as np

from .config import Config
from .features import Features
from .subs import Event


@dataclass
class Shot:
    id: int
    start: float
    end: float
    f0: int  # first feature frame (inclusive)
    f1: int  # last feature frame (exclusive)
    sig: np.ndarray  # median thumbnail
    angle: int = -1
    section: str = "main"
    poster: float = 0.0  # still time for the shot log, set by segment()

    @property
    def dur(self) -> float:
        return self.end - self.start


@dataclass
class Tile:
    start: float
    end: float
    angle: int
    anchor: np.ndarray
    shots: list[int] = field(default_factory=list)  # covered shot ids, first = origin
    size: str = "m"
    origin: str = "angle"  # angle | novelty | song
    poster: float = 0.0  # still time, set by segment()


@dataclass
class Beat:
    kind: str  # exchange | montage | shot | action | song
    section: str
    shots: list[int]
    start: float = 0.0
    end: float = 0.0
    tiles: list[Tile] = field(default_factory=list)
    lines: list[int] = field(default_factory=list)  # indexes into dialogue list
    signs: list[int] = field(default_factory=list)
    songs: list[int] = field(default_factory=list)
    merged_exchange: bool = False


# ---------------------------------------------------------------- metrics


def distance(a: np.ndarray, b: np.ndarray) -> float:
    """Frame distance, 0..1, insensitive to small local change such as lip flap.

    Mean of absolute difference over the coarse colour grid, blended with the
    fraction of grid cells that changed clearly (so a person moving across the
    frame counts even though their mean contribution is small).
    """
    d = np.abs(a.astype(np.float32) - b.astype(np.float32)).mean(axis=-1)
    return float(0.5 * d.mean() + 0.5 * (d > 0.12).mean())


def to_thumbs(rgb: np.ndarray) -> np.ndarray:
    return rgb.astype(np.float32) / 255.0


# ------------------------------------------------------------------ shots


def make_shots(feat: Features, thumbs: np.ndarray) -> list[Shot]:
    n = len(thumbs)
    shots = []
    for i, (a, b) in enumerate(feat.cuts):
        f0 = min(round(a * feat.fps), n - 1)
        f1 = min(max(round(b * feat.fps), f0 + 1), n)
        shots.append(
            Shot(i, float(a), float(b), f0, f1, np.median(thumbs[f0:f1], axis=0))
        )
    return shots


def assign_angles(shots: list[Shot], cfg: Config) -> None:
    """Same angle id for similar signatures within a sliding window."""
    latest: dict[int, Shot] = {}
    next_id = 0
    for s in shots:
        latest = {
            a: p for a, p in latest.items() if p.end >= s.start - cfg.angle_window_s
        }
        best, best_d = None, cfg.angle_dist
        for a, p in latest.items():
            d = distance(s.sig, p.sig)
            if d < best_d:
                best, best_d = a, d
        if best is None:
            best = next_id
            next_id += 1
        s.angle = best
        latest[best] = s


def mark_sections(shots: list[Shot], ranges: list[tuple[float, float, str]]) -> None:
    for s in shots:
        mid = (s.start + s.end) / 2
        for a, b, name in ranges:
            if a <= mid < b:
                s.section = name.lower()


# ------------------------------------------------------------- grouping


def _alternates(seq: list[int]) -> bool:
    """True if some angle returns after a different angle (A B A), not just A A A."""
    last: dict[int, int] = {}
    for i, a in enumerate(seq):
        if a in last and any(x != a for x in seq[last[a] + 1 : i]):
            return True
        last[a] = i
    return False


def _is_exchange(run: list[Shot], cfg: Config) -> bool:
    angles = {s.angle for s in run}
    return (
        len(run) >= cfg.exchange_min_shots
        and len(angles) <= cfg.exchange_max_angles
        and _alternates([s.angle for s in run])
    )


def _trim_singletons(run: list[Shot], cfg: Config) -> list[Shot]:
    """Drop leading/trailing shots whose angle appears once, if the rest still qualifies."""
    changed = True
    while changed and len(run) > cfg.exchange_min_shots:
        changed = False
        counts: dict[int, int] = {}
        for s in run:
            counts[s.angle] = counts.get(s.angle, 0) + 1
        for cand in (run[1:], run[:-1]):
            dropped = run[0] if cand is run[1:] else run[-1]
            if counts[dropped.angle] == 1 and _is_exchange(cand, cfg):
                run, changed = cand, True
                break
    return run


def _split_by_duration(run: list[Shot], cap: float) -> list[list[Shot]]:
    out, cur = [], []
    for s in run:
        if cur and s.end - cur[0].start > cap:
            out.append(cur)
            cur = []
        cur.append(s)
    if cur:
        out.append(cur)
    return out


def group_shots(
    shots: list[Shot], cfg: Config, dialogue: list[Event] | None = None
) -> list[Beat]:
    """Initial beats: exchanges, montages, single shots. Never crosses a section."""
    beats: list[Beat] = []
    i, n = 0, len(shots)
    singles: list[Shot] = []
    dialogue = dialogue or []

    def silent(s: Shot) -> bool:
        return not any(_overlap(e.start, e.end, s.start, s.end) > 0.1 for e in dialogue)

    def compact(s: Shot) -> bool:
        """Short shots, or short silent ones, may share a montage beat."""
        return s.dur < cfg.montage_shot_s or (s.dur < cfg.silent_group_s and silent(s))

    def flush_singles() -> None:
        j = 0
        while j < len(singles):
            k = j
            while k < len(singles) and compact(singles[k]):
                k += 1
            if k - j >= cfg.montage_min_shots:
                for c in range(j, k, cfg.montage_max_tiles):
                    chunk = singles[c : min(k, c + cfg.montage_max_tiles)]
                    kind = "montage" if len(chunk) >= cfg.montage_min_shots else "shot"
                    beats.append(Beat(kind, chunk[0].section, [s.id for s in chunk]))
                j = k
            else:
                beats.append(Beat("shot", singles[j].section, [singles[j].id]))
                j += 1
        singles.clear()

    while i < n:
        sec = shots[i].section
        if sec != "main":
            j = i
            while j < n and shots[j].section == sec:
                j += 1
            flush_singles()
            beats.append(Beat("song", sec, [s.id for s in shots[i:j]]))
            i = j
            continue
        j, angles = i, set()
        while (
            j < n
            and shots[j].section == "main"
            and (shots[j].angle in angles or len(angles) < cfg.exchange_max_angles)
        ):
            angles.add(shots[j].angle)
            j += 1
        run = _trim_singletons(shots[i:j], cfg)
        if _is_exchange(run, cfg):
            lead = shots[i : i + shots[i:j].index(run[0])]
            singles.extend(lead)
            flush_singles()
            for piece in _split_by_duration(run, cfg.max_beat_s):
                if _is_exchange(piece, cfg):
                    beats.append(Beat("exchange", "main", [s.id for s in piece]))
                else:
                    singles.extend(piece)
                    flush_singles()
            tail_start = i + shots[i:j].index(run[0]) + len(run)
            singles.extend(shots[tail_start:j])
            flush_singles()
            i = j
        else:
            singles.append(shots[i])
            i += 1
    flush_singles()
    return beats


# ------------------------------------------------------- lines and merging


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def merge_crossing(
    beats: list[Beat], shots: list[Shot], dialogue: list[Event], cfg: Config
) -> list[Beat]:
    """Keep a line that straddles a cut in one beat by merging adjacent beats."""
    spans = [(shots[b.shots[0]].start, shots[b.shots[-1]].end) for b in beats]
    union = list(range(len(beats)))  # beat -> group head

    def find(x: int) -> int:
        while union[x] != x:
            x = union[x]
        return x

    for ev in dialogue:
        dur = max(ev.end - ev.start, 1e-6)
        ov = [(k, _overlap(ev.start, ev.end, *sp)) for k, sp in enumerate(spans)]
        ov = [(k, o) for k, o in ov if o > 0]
        if len(ov) < 2:
            continue
        ov.sort(key=lambda t: t[0])
        for (k1, o1), (k2, o2) in itertools.pairwise(ov):
            minor = min(o1, o2)
            if minor < cfg.cross_min_s or minor / dur < cfg.cross_frac:
                continue
            if beats[k1].section != beats[k2].section or beats[k1].section != "main":
                continue
            h1, h2 = find(k1), find(k2)
            if h1 == h2:
                continue
            lo, hi = min(h1, h2), max(h1, h2)
            members = [k for k in range(len(beats)) if find(k) in (lo, hi)]
            start, end = spans[min(members)][0], spans[max(members)][1]
            if end - start <= cfg.max_beat_s:
                union[hi] = lo
    out: list[Beat] = []
    for k, b in enumerate(beats):
        if find(k) == k:
            out.append(b)
        else:
            head = out[-1]
            head.shots += b.shots
            head.merged_exchange |= b.kind == "exchange" or b.merged_exchange
            head.kind = (
                "exchange"
                if head.kind == "exchange" or b.kind == "exchange"
                else "shot"
            )
    return out


# ------------------------------------------------------------------ tiles


def tile_beat(beat: Beat, shots: list[Shot], thumbs: np.ndarray, cfg: Config) -> None:
    """One tile per distinct angle, plus novelty tiles inside long or changing shots."""
    tiles: list[Tile] = []
    if beat.kind == "song":
        _tile_song(beat, shots, thumbs, cfg)
        return
    novelty_tiles = 0
    for sid in beat.shots:
        s = shots[sid]
        first = thumbs[s.f0]
        match = None
        for t in reversed(tiles):
            if t.angle == s.angle and distance(t.anchor, first) <= cfg.novelty_dist:
                match = t
                break
        if match is None:
            match = Tile(
                s.start, min(s.end, s.start + cfg.tile_max_s), s.angle, first, [sid]
            )
            tiles.append(match)
        else:
            match.shots.append(sid)
        anchor, last_new = match.anchor, s.start
        for f in range(s.f0, s.f1):
            t = s.start + (f - s.f0) / cfg.sample_fps
            if t - last_new < cfg.novelty_min_s or s.end - t < cfg.novelty_tail_s:
                continue
            if distance(thumbs[f], anchor) > cfg.novelty_dist:
                nt = Tile(
                    t,
                    min(s.end, t + cfg.tile_max_s),
                    s.angle,
                    thumbs[f],
                    [sid],
                    origin="novelty",
                )
                # the previous tile of this shot now ends where the new one starts
                tiles.append(nt)
                anchor, last_new = nt.anchor, t
                novelty_tiles += 1
    for a, b in itertools.pairwise(tiles):
        if a.shots[-1] == b.shots[0] and b.origin == "novelty" and a.end > b.start:
            a.end = b.start
    beat.tiles = tiles
    if beat.kind == "montage":
        for t in tiles:
            if t.end - t.start < cfg.montage_shot_s + 1e-6:
                t.size = "s"
    elif beat.kind == "shot" and novelty_tiles >= 2:
        beat.kind = "action"
    if beat.kind in ("shot", "action"):
        for t in tiles:
            if t.end - t.start >= cfg.tile_big_s - 1e-6 and len(tiles) <= 2:
                t.size = "l"


def _tile_song(beat: Beat, shots: list[Shot], thumbs: np.ndarray, cfg: Config) -> None:
    a, b = shots[beat.shots[0]].start, shots[beat.shots[-1]].end
    n = max(1, min(cfg.song_tiles, len(beat.shots)))
    span = (b - a) / n
    tiles = []
    for k in range(n):
        mid = a + (k + 0.5) * span
        t0 = max(a, mid - 1.0)
        owner = next((s for s in shots if s.start <= mid < s.end), shots[beat.shots[0]])
        tiles.append(
            Tile(t0, min(b, t0 + 2.0), owner.angle, thumbs[owner.f0], [], "s", "song")
        )
    for sid in beat.shots:
        mid = (shots[sid].start + shots[sid].end) / 2
        k = min(n - 1, int((mid - a) / span))
        tiles[k].shots.append(sid)
    beat.tiles = [t for t in tiles if t.shots] or tiles[:1]


# --------------------------------------------------------------- posters


def frame_levels(thumbs: np.ndarray) -> np.ndarray:
    """How bright the brightest part of each frame is, 0..1.

    A fade darkens the highlights along with everything else, while a night scene
    keeps some, so a high percentile separates the two where the mean does not. The
    plain channel average is used because luma would count blue night art as black.
    """
    return np.percentile(thumbs.mean(axis=-1).reshape(len(thumbs), -1), 98, axis=1)


def pick_poster(
    start: float, end: float, levels: np.ndarray, fps: float, cfg: Config
) -> float:
    """Midpoint of the range, or the nearest lit moment in it if that is near-black."""
    mid = start + (end - start) / 2
    at_mid = min(int(mid * fps + 1e-6), len(levels) - 1)
    if levels[at_mid] >= cfg.poster_black_level:
        return round(mid, 3)
    # ffmpeg's fps filter fills sample i with the last source frame before
    # (i + 0.5) / fps, so a sample closer to the end than that may show the next shot.
    times = np.arange(len(levels)) / fps
    inside = (times >= start) & (times + 0.5 / fps <= end + 1e-6)
    lit = inside & (levels >= cfg.poster_lit_level)
    if not lit.any():
        return round(mid, 3)
    # Skip the murky part of a fade: ask for half the brightness this range usually
    # has when lit. The median keeps a single flash from setting the bar.
    good = np.flatnonzero(lit & (levels >= np.median(levels[lit]) / 2))
    best = min(good, key=lambda i: (abs(times[i] - mid), -levels[i]))
    return round(float(times[best]), 3)


def set_posters(
    shots: list[Shot], beats: list[Beat], thumbs: np.ndarray, fps: float, cfg: Config
) -> None:
    levels = frame_levels(thumbs)
    for s in shots:
        end = min(s.end, s.start + cfg.tile_max_s)
        s.poster = pick_poster(s.start, end, levels, fps, cfg)
    for b in beats:
        for t in b.tiles:
            t.poster = pick_poster(t.start, t.end, levels, fps, cfg)


# ------------------------------------------------------------- assembly


def assign_events(
    beats: list[Beat], shots: list[Shot], events: list[Event], kind: str
) -> None:
    spans = [(shots[b.shots[0]].start, shots[b.shots[-1]].end) for b in beats]
    for idx, ev in enumerate(events):
        if ev.kind != kind:
            continue
        ov = [_overlap(ev.start, ev.end, *sp) for sp in spans]
        if max(ov) > 0:
            k = int(np.argmax(ov))
        else:  # event outside video or in a gap: nearest beat by midpoint
            mid = (ev.start + ev.end) / 2
            k = int(np.argmin([abs(mid - (a + b) / 2) for a, b in spans]))
        target = {
            "dialogue": beats[k].lines,
            "sign": beats[k].signs,
            "song": beats[k].songs,
        }[kind]
        target.append(idx)


@dataclass
class Segmentation:
    shots: list[Shot]
    beats: list[Beat]
    events: list[Event]
    stats: dict


def segment(
    feat: Features,
    events: list[Event],
    ranges: list[tuple[float, float, str]],
    cfg: Config,
) -> Segmentation:
    thumbs = to_thumbs(feat.rgb)
    shots = make_shots(feat, thumbs)
    assign_angles(shots, cfg)
    mark_sections(shots, ranges)
    dialogue = [e for e in events if e.kind == "dialogue"]
    beats = group_shots(shots, cfg, dialogue)
    n_initial = len(beats)
    beats = merge_crossing(beats, shots, dialogue, cfg)
    for b in beats:
        tile_beat(b, shots, thumbs, cfg)
        b.start = shots[b.shots[0]].start
        b.end = shots[b.shots[-1]].end
    set_posters(shots, beats, thumbs, feat.fps, cfg)
    for k in ("dialogue", "sign", "song"):
        assign_events(beats, shots, events, k)
    stats = {"initial_beats": n_initial, "dialogue_merges": n_initial - len(beats)}
    return Segmentation(shots, beats, events, stats)
