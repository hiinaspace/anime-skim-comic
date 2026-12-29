"""Poster choice: the midpoint, unless a fade makes it near-black."""

import numpy as np
import pytest

from anime_skim_comic import episode, segment
from anime_skim_comic.config import Config
from anime_skim_comic.features import Features

FPS = 8.0
CFG = Config()


def picture(seed: int = 1) -> np.ndarray:
    return np.random.default_rng(seed).integers(0, 256, (18, 32, 3), dtype=np.uint8)


def frames(gains, base: np.ndarray | None = None) -> np.ndarray:
    base = picture() if base is None else base
    return np.stack([(base * g).astype(np.uint8) for g in gains])


def pick(rgb: np.ndarray, start: float = 0.0, end: float | None = None):
    levels = segment.frame_levels(segment.to_thumbs(rgb))
    end = len(rgb) / FPS if end is None else end
    t = segment.pick_poster(start, end, levels, FPS, CFG)
    return t, levels


def test_fade_in_moves_later_and_past_the_murky_part():
    # black until 1.75 s, full brightness from 2.5 s; the midpoint is 1.5 s
    gains = np.clip((np.arange(24) - 14) / 6, 0, 1)
    t, levels = pick(frames(gains))
    assert 1.5 < t < 2.5
    assert levels[int(t * FPS)] >= levels.max() / 2 * 0.95


def test_fade_out_moves_earlier():
    gains = np.clip((10 - np.arange(24)) / 6, 0, 1)
    t, levels = pick(frames(gains))
    assert 0.5 < t < 1.5
    assert levels[int(t * FPS)] >= levels.max() / 2 * 0.95


def test_dip_to_black_takes_the_nearer_side():
    gains = np.ones(24)
    gains[9:14] = 0  # the lit frames either side are 0.5 s before, 0.25 s after
    assert pick(frames(gains))[0] == 1.75


def test_all_black_keeps_midpoint():
    assert pick(frames(np.zeros(24)))[0] == 1.5
    # nor does a barely visible change count as clearly brighter
    assert pick(frames(np.linspace(0.02, 0.12, 24)))[0] == 1.5


def test_dark_but_readable_scene_keeps_midpoint():
    # a dim blue room, mean well under the threshold, with a lamp over 2% of it,
    # which then cuts to something far brighter within the same range
    night = np.zeros((18, 32, 3), np.uint8)
    night[:] = (4, 6, 22)
    night[4:7, 10:14] = (90, 80, 60)
    rgb = np.concatenate([frames(np.ones(18), night), frames(np.ones(6))])
    assert rgb[12].mean() / 255 < CFG.poster_black_level
    assert pick(rgb)[0] == 1.5


def test_fade_up_to_a_dark_scene_still_moves():
    gains = np.where(np.arange(24) < 16, 0, 0.25)
    assert pick(frames(gains))[0] == 2.0


def test_normal_scene_keeps_midpoint():
    assert pick(frames(np.ones(24)))[0] == 1.5
    assert pick(frames(np.ones(24)), 0.1, 2.84)[0] == 1.47  # not a sample time


def test_one_flash_does_not_set_the_bar():
    gains = np.where(np.arange(24) < 15, 0, 0.35)
    gains[22] = 1
    assert pick(frames(gains))[0] == 1.875


@pytest.mark.parametrize("gain", [0.0, 1.0])
def test_one_frame_range_keeps_midpoint(gain):
    gains = np.ones(24)
    gains[8] = gain
    rgb = frames(gains)
    assert pick(rgb, 1.0, 1.125)[0] == 1.062
    assert pick(rgb, 1.01, 1.05)[0] == 1.03  # holds no sample at all
    assert pick(rgb[:1])[0] == 0.062


def test_never_leaves_its_range():
    gains = np.ones(40)
    gains[10:30] = 0  # lit on both sides of a black range
    assert pick(frames(gains), 1.25, 3.75)[0] == 2.5
    # sample 30 (3.75 s) may already show the shot that starts at 3.8 s
    assert pick(frames(gains), 1.25, 3.8)[0] == 2.525


def test_segment_sets_tile_and_shot_posters():
    gains = np.ones(80)
    gains[:14] = 0  # the first shot opens on black past its tile's midpoint
    rgb = np.concatenate([frames(gains[:40]), frames(gains[40:], picture(2))])
    feat = Features(FPS, rgb, np.array([[0.0, 5.0], [5.0, 10.0]]), 10.0)
    seg = segment.segment(feat, [], [], CFG)
    ep = episode.build(
        seg, CFG, title="t", src_id="x", duration=10.0, size=(854, 480),
        chapters=[], ranges=[],
    )  # fmt: skip
    assert [s["poster_t"] for s in ep["shots"]] == [1.75, 6.5]
    tiles = [t for b in ep["beats"] for t in b["tiles"]]
    assert {t["start"]: t["poster_t"] for t in tiles}[5.0] == 6.5
    for t in tiles:
        assert t["start"] <= t["poster_t"] < t["end"]
        assert gains[int(t["poster_t"] * FPS)] == 1
