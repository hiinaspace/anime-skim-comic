"""Command line: build, serve, contact-sheet."""

from __future__ import annotations

import argparse
import dataclasses
import json
import shutil
import sys
import time
from pathlib import Path

from . import episode as ep_mod
from . import features, media, subs
from .config import Config
from .segment import segment
from .server import serve
from .summary import summarize

VIEWER = Path(__file__).parent / "viewer"


def add_config_flags(p: argparse.ArgumentParser) -> None:
    for f in dataclasses.fields(Config):
        default = f.default
        p.add_argument(
            "--" + f.name.replace("_", "-"),
            dest=f.name,
            type=type(default),
            default=default,
            help=f"(default {default})",
        )


def config_from(args: argparse.Namespace) -> Config:
    return Config(**{f.name: getattr(args, f.name) for f in dataclasses.fields(Config)})


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def prepare(video: Path, out: Path, cfg: Config, *, with_full: bool = True):
    """Stages 1-3 (all cached): subtitles, proxy, features."""
    out.mkdir(parents=True, exist_ok=True)
    info = subs.probe_streams(video)
    stream = subs.pick_subtitle_stream(info["streams"])
    sub_path = subs.extract_subtitles(video, stream, out)
    log(
        f"subtitles: stream {stream['index']} ({stream.get('codec_name')}) -> {sub_path.name}"
    )
    full = out / "full.mp4"
    t = time.time()
    if not full.exists():
        media.encode_full(video, info["streams"], full, cfg)
        log(
            f"full.mp4 encoded in {time.time() - t:.0f}s, {full.stat().st_size / 1e6:.1f} MB"
        )
    feat = features.load_or_compute(full, out / "features.npz", cfg.sample_fps)
    events = subs.load_events(sub_path)
    ranges = subs.song_ranges(info.get("chapters", []), events)
    return info, feat, events, ranges


def cmd_build(args: argparse.Namespace) -> int:
    cfg = config_from(args)
    video, out = Path(args.video), Path(args.output)
    try:
        info, feat, events, ranges = prepare(video, out, cfg)
    except subs.SubtitleError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    seg = segment(feat, events, ranges, cfg)
    vs = next(s for s in info["streams"] if s.get("codec_type") == "video")
    h = round(cfg.full_width * vs["height"] / vs["width"] / 2) * 2
    ep = ep_mod.build(
        seg, cfg, title=video.stem, src_id=media.source_id(video), duration=feat.duration,
        size=(cfg.full_width, h), chapters=info.get("chapters", []), ranges=ranges,
    )  # fmt: skip
    (out / "episode.json").write_text(
        json.dumps(ep, ensure_ascii=False, separators=(",", ":"))
    )
    for f in VIEWER.iterdir():
        shutil.copy2(f, out / f.name)
    print(json.dumps(ep["stats"], indent=1))
    print("invariants:", json.dumps(ep["invariants"], indent=1))
    if any(v != "ok" for v in ep["invariants"].values()):
        log("INVARIANT FAILURE")
        return 1
    if args.only != "segment":
        t = time.time()
        res = media.ensure_tiles(
            out / "full.mp4", out, ep_mod.tiles_needing_media(ep), cfg, args.jobs
        )
        log(f"media: {res} in {time.time() - t:.0f}s")
        sizes = {
            d: sum(f.stat().st_size for f in (out / d).glob("*")) / 1e6 for d in "pcs"
        }
        log("media MB: " + ", ".join(f"{k}={v:.1f}" for k, v in sizes.items()))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    serve(Path(args.dir), args.host, args.port)
    return 0


def cmd_sheet(args: argparse.Namespace) -> int:
    from .debugsheet import contact_sheet

    cfg = config_from(args)
    out = Path(args.dir)
    ep = json.loads((out / "episode.json").read_text())
    feat = features.Features.load(out / "features.npz")
    events = subs.load_events(next(out.glob("subs.*")))
    ranges = [(s["start"], s["end"], s["name"]) for s in ep["sections"]]
    seg = segment(feat, events, ranges, cfg)
    contact_sheet(seg, out / "full.mp4", args.start, args.end, Path(args.output))
    print(json.dumps(summarize(seg, feat.duration)))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="anime-skim-comic")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build the page data and media for one episode")
    b.add_argument("video")
    b.add_argument("-o", "--output", required=True)
    b.add_argument("--only", choices=["segment"], help="skip media encoding")
    b.add_argument("--jobs", type=int, default=6, help="parallel media encodes")
    add_config_flags(b)
    b.set_defaults(fn=cmd_build)
    s = sub.add_parser("serve", help="serve a built directory (HTTP Range supported)")
    s.add_argument("dir")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(fn=cmd_serve)
    c = sub.add_parser(
        "sheet", help="debug contact sheet of beats from cached features"
    )
    c.add_argument("dir")
    c.add_argument("--start", type=float, default=0)
    c.add_argument("--end", type=float, default=120)
    c.add_argument("-o", "--output", required=True)
    add_config_flags(c)
    c.set_defaults(fn=cmd_sheet)
    args = ap.parse_args(argv)
    return args.fn(args)
