import numpy as np

from anime_skim_comic import segment, summary
from anime_skim_comic.config import Config
from anime_skim_comic.features import Features
from anime_skim_comic.subs import Event

FPS = 8.0


def pattern(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, (18, 32, 3), dtype=np.uint8)


def make_feat(spec: list[tuple[float, int, str]]) -> Features:
    """spec: (duration, angle_pattern, motion) with motion in still|talk|move."""
    frames, cuts, t = [], [], 0.0
    for dur, seed, motion in spec:
        base = pattern(seed)
        n = int(dur * FPS)
        for i in range(n):
            f = base.copy()
            if motion == "talk" and i % 2:
                f[8:10, 14:17] = 255 - f[8:10, 14:17]  # lip flap: a couple of cells
            if motion == "move":
                f = np.roll(base, (i // 3) * 6, axis=1)  # whole picture shifts
            frames.append(f)
        cuts.append([t, t + n / FPS])
        t += n / FPS
    return Features(FPS, np.stack(frames), np.array(cuts), t)


def run(spec, events=(), ranges=(), **kw):
    cfg = Config(**kw)
    feat = make_feat(spec)
    seg = segment.segment(feat, list(events), list(ranges), cfg)
    return seg, feat


def test_dialogue_flip_collapses_to_one_beat():
    spec = [
        (2, 1, "talk"),
        (2, 2, "talk"),
        (2, 1, "talk"),
        (2, 2, "talk"),
        (2, 1, "talk"),
    ]
    lines = [Event(i * 2 + 0.2, i * 2 + 1.8, f"line {i}") for i in range(5)]
    seg, feat = run(spec, lines)
    assert [b.kind for b in seg.beats] == ["exchange"]
    assert len(seg.beats[0].tiles) == 2  # one per angle; lip flap is no novelty
    assert len(seg.beats[0].lines) == 5
    assert all(v == "ok" for v in summary.check_invariants(seg, feat.duration).values())


def test_distinct_shots_stay_separate_beats():
    spec = [(4, 1, "still"), (4, 2, "still"), (4, 3, "still")]
    seg, _ = run(spec)
    assert len(seg.beats) == 3


def test_novelty_split_in_long_moving_shot_but_not_talking_shot():
    seg, _ = run([(10, 5, "move")])
    assert len(seg.beats[0].tiles) >= 3
    assert seg.beats[0].kind == "action"
    seg, _ = run([(10, 5, "talk")])
    assert len(seg.beats[0].tiles) == 1


def test_silent_shots_get_tiles_and_group_as_montage():
    spec = [(1.5, i, "still") for i in range(10, 14)]
    seg, _feat = run(spec)
    assert len(seg.beats) == 1 and seg.beats[0].kind == "montage"
    assert len(seg.beats[0].tiles) == 4  # nothing dropped for lack of lines


def test_line_crossing_a_cut_keeps_beat_together():
    spec = [(5, 1, "still"), (5, 2, "still"), (5, 3, "still")]
    seg, _ = run(spec, [Event(3.5, 6.5, "spans the cut")])
    assert len(seg.beats) == 2 and seg.beats[0].lines == [0]


def test_song_range_collapses():
    spec = [(3, i, "still") for i in range(20, 28)]
    seg, feat = run(spec, ranges=[(6.0, 18.0, "op")], song_tiles=3)
    kinds = [b.kind for b in seg.beats]
    assert kinds.count("song") == 1
    song = next(b for b in seg.beats if b.kind == "song")
    assert len(song.tiles) == 3
    assert all(v == "ok" for v in summary.check_invariants(seg, feat.duration).values())


def test_invariants_detect_gap():
    seg, feat = run([(4, 1, "still"), (4, 2, "still")])
    seg.beats[1].start += 0.5
    assert summary.check_invariants(seg, feat.duration)["beats_contiguous"] != "ok"
