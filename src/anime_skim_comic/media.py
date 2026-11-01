"""Media generation (CPU only). Everything is cached by content key."""

from __future__ import annotations

import hashlib
import math
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .config import Config


def key(*parts: object) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


def source_id(video: Path) -> str:
    st = video.stat()
    return key(video.name, st.st_size, int(st.st_mtime))


def pick_audio_index(streams: list[dict]) -> int:
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    if not audio:
        return -1
    for s in audio:
        if (s.get("tags", {}).get("language") or "").lower() in ("jpn", "ja"):
            return audio.index(s)
    return 0


def encode_full(video: Path, streams: list[dict], dest: Path, cfg: Config) -> None:
    if dest.exists():
        return
    a = pick_audio_index(streams)
    cmd = ["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(video), "-map", "0:v:0"]
    if a >= 0:
        cmd += ["-map", f"0:a:{a}"]
    fps = _fps(streams)
    gop = max(1, round(2 * fps))
    cmd += [
        "-vf", f"scale={cfg.full_width}:-2,format=yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", "-tune", "animation",
        "-crf", str(cfg.full_crf), "-g", str(gop), "-keyint_min", str(gop), "-sc_threshold", "0",
        "-c:a", "aac", "-b:a", "80k", "-ac", "2", "-sn", "-movflags", "+faststart",
    ]  # fmt: skip
    tmp = dest.with_name(dest.stem + ".tmp.mp4")
    subprocess.run([*cmd, str(tmp)], check=True)
    tmp.rename(dest)


def _fps(streams: list[dict]) -> float:
    for s in streams:
        if s.get("codec_type") == "video":
            n, _, d = (
                s.get("avg_frame_rate") or s.get("r_frame_rate") or "24/1"
            ).partition("/")
            try:
                return float(n) / float(d or 1)
            except (ValueError, ZeroDivisionError):
                return 24.0
    return 24.0


def frames_for(dur: float, cfg: Config) -> int:
    return max(1, min(24, math.ceil(dur * cfg.flip_fps)))


def tile_urls(start: float, end: float, poster: float, src: str, cfg: Config) -> dict:
    """Content-addressed names for one tile's media."""
    p = key(src, "poster", poster, cfg.poster_width)
    c = key(src, "clip", start, end, cfg.motion_width, cfg.clip_crf)
    s = key(src, "sheet", start, end, cfg.motion_width, cfg.flip_fps)
    return {
        "poster": f"p/{p}.webp",
        "clip": f"c/{c}.mp4",
        "sheet": f"s/{s}.webp",
        "frames": frames_for(end - start, cfg),
    }


def _jobs(full, out, t, cfg, kinds):
    base = ["ffmpeg", "-nostdin", "-y", "-v", "error"]
    start, end, poster, urls = t["start"], t["end"], t["poster"], t["urls"]
    dur = max(end - start, 0.2)
    if "poster" in kinds:
        yield out / urls["poster"], [
            *base, "-ss", f"{poster:.3f}", "-i", str(full), "-frames:v", "1",
            "-vf", f"scale={cfg.poster_width}:-2", "-c:v", "libwebp", "-quality", "72",
        ]  # fmt: skip
    if "clip" in kinds:
        yield out / urls["clip"], [
            *base, "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(full), "-an",
            "-vf", f"scale={cfg.motion_width}:-2,format=yuv420p", "-c:v", "libx264",
            "-preset", "veryfast", "-tune", "animation", "-crf", str(cfg.clip_crf),
            "-g", "24", "-movflags", "+faststart",
        ]  # fmt: skip
    if "sheet" in kinds:
        n = urls["frames"]
        yield out / urls["sheet"], [
            *base, "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(full),
            "-vf", f"fps={cfg.flip_fps},scale={cfg.motion_width}:-2,tile={n}x1:padding=0",
            "-frames:v", "1", "-c:v", "libwebp", "-quality", str(cfg.sheet_quality),
        ]  # fmt: skip


def _run(job: tuple[Path, list[str]]) -> tuple[bool, Path]:
    dest, cmd = job
    if dest.exists():
        return False, dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name("tmp_" + dest.name)
    subprocess.run([*cmd, str(tmp)], check=True)
    tmp.rename(dest)
    return True, dest


def ensure_tiles(
    full: Path,
    out: Path,
    tiles: list[dict],
    cfg: Config,
    workers: int = 6,
    kinds: tuple[str, ...] = ("poster", "clip", "sheet"),
) -> dict:
    """Make missing posters, clips and sheets for tile dicts (start/end/poster/urls)."""
    jobs = {}
    for t in tiles:
        for dest, cmd in _jobs(full, out, t, cfg, kinds):
            jobs[dest] = (dest, cmd)
    with ThreadPoolExecutor(workers) as ex:
        results = list(ex.map(_run, jobs.values()))
    made = sum(1 for m, _ in results if m)
    return {"jobs": len(jobs), "encoded": made}
