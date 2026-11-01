"""Per-frame feature extraction (cached) and hard-cut detection."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

FEAT_W, FEAT_H = 32, 18


@dataclass
class Features:
    fps: float  # sampling rate
    rgb: np.ndarray  # (N, FEAT_H, FEAT_W, 3) uint8, frame i is at t = i / fps
    cuts: np.ndarray  # (M, 2) hard-cut shots, seconds [start, end)
    duration: float

    def save(self, path: Path) -> None:
        np.savez_compressed(
            path, fps=self.fps, rgb=self.rgb, cuts=self.cuts, duration=self.duration
        )

    @classmethod
    def load(cls, path: Path) -> Features:
        z = np.load(path)
        return cls(float(z["fps"]), z["rgb"], z["cuts"], float(z["duration"]))


def sample_frames(video: Path, fps: float) -> np.ndarray:
    """Decode the whole video once to tiny RGB frames at `fps` (CPU only)."""
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(video), "-map", "0:v:0", "-an",
        "-vf", f"fps={fps},scale={FEAT_W}:{FEAT_H}:flags=area",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]  # fmt: skip
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    size = FEAT_W * FEAT_H * 3
    n = len(raw) // size
    return np.frombuffer(raw[: n * size], np.uint8).reshape(n, FEAT_H, FEAT_W, 3)


def detect_cuts(video: Path) -> np.ndarray:
    from scenedetect import ContentDetector, detect

    scenes = detect(str(video), ContentDetector(), show_progress=False)
    return np.array([[a.seconds, b.seconds] for a, b in scenes], dtype=np.float64)


def probe_duration(video: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return float(out.strip())


def compute(video: Path, fps: float) -> Features:
    duration = probe_duration(video)
    rgb = sample_frames(video, fps)
    cuts = detect_cuts(video)
    if len(cuts) == 0:
        cuts = np.array([[0.0, duration]])
    cuts[0, 0] = 0.0
    cuts[-1, 1] = duration
    return Features(fps, rgb, cuts, duration)


def load_or_compute(video: Path, cache: Path, fps: float) -> Features:
    if cache.exists():
        f = Features.load(cache)
        if f.fps == fps:
            return f
    f = compute(video, fps)
    f.save(cache)
    return f
