"""All tunable thresholds in one place. Every field is exposed as a CLI flag."""

from dataclasses import dataclass


@dataclass
class Config:
    # features
    sample_fps: float = 8.0  # feature sampling rate
    # angle clusters
    angle_window_s: float = 60.0  # how far back a shot may match an earlier angle
    angle_dist: float = 0.15  # max signature distance (0..1) for the same angle
    # exchange merge (too many cuts)
    exchange_min_shots: int = 3
    exchange_max_angles: int = 3
    max_beat_s: float = 45.0  # exchanges longer than this are split at a shot boundary
    # novelty split (too few cuts)
    novelty_dist: float = 0.17  # distance from tile anchor that starts a new tile
    novelty_min_s: float = 1.5  # minimum spacing between novelty tiles in one shot
    novelty_tail_s: float = 0.75  # a novelty tile needs at least this much material
    # montage
    montage_shot_s: float = 1.0  # shots shorter than this are montage candidates
    silent_group_s: float = (
        3.0  # silent shots shorter than this also group into montages
    )
    montage_min_shots: int = 2
    montage_max_tiles: int = 6
    # dialogue crossing a cut keeps both sides in one beat if the minor side is this big
    cross_min_s: float = 0.4
    cross_frac: float = 0.25
    # tiles
    tile_max_s: float = 3.0  # what a tile animates
    tile_big_s: float = 3.0  # a novel shot at least this long gets a large tile
    song_tiles: int = 4  # tiles for a collapsed OP/ED section
    # media
    poster_width: int = 480
    motion_width: int = 320
    flip_fps: float = 6.0
    sheet_quality: int = 60
    full_width: int = 854
    full_crf: int = 28
    clip_crf: int = 30
    zoetrope_segment_s: float = 10.0
