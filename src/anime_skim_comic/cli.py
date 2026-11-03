"""Command line: build, serve, export, contact-sheet."""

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
from .export import export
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


def choose_subtitles(video: Path, out: Path, streams: list[dict], override: int | None):
    """Pick the subtitle track; returns (stream, path, report dict). Cached in subs.json."""
    cand = subs.english_text_streams(streams)
    paths = subs.extract_subtitles(video, cand, out)
    chars = {i: subs.dialogue_chars(p) for i, p in paths.items()}
    if override is not None:
        stream = next((s for s in cand if s["index"] == override), None)
        if stream is None:
            ids = [s["index"] for s in cand]
            raise subs.SubtitleError(
                f"--sub-track {override} is not an English text track (candidates: {ids})"
            )
        why = "--sub-track override"
    else:
        stream = subs.pick_subtitle_stream(streams, chars)
        flagged = [s["index"] for s in cand if subs.is_flagged_aux(s)]
        why = (
            "most dialogue text among English tracks"
            if len(cand) > 1
            else "only English text track"
        )
        if flagged:
            why += f" (skipped forced/signs/SDH-titled: {flagged})"
    report = {
        "index": stream["index"],
        "title": stream.get("tags", {}).get("title", ""),
        "why": why,
        "candidates": [
            {
                "index": s["index"],
                "title": s.get("tags", {}).get("title", ""),
                "default": bool(s.get("disposition", {}).get("default")),
                "forced": bool(s.get("disposition", {}).get("forced")),
                "dialogue_chars": chars[s["index"]],
            }
            for s in cand
        ],
    }
    (out / "subs.json").write_text(json.dumps(report, indent=1))
    return stream, paths[stream["index"]], report


def prepare(video: Path, out: Path, cfg: Config, sub_track: int | None = None):
    """Stages 1-3 (all cached): subtitles, proxy, features."""
    out.mkdir(parents=True, exist_ok=True)
    info = subs.probe_streams(video)
    stream, sub_path, report = choose_subtitles(video, out, info["streams"], sub_track)
    for c in report["candidates"]:
        mark = "->" if c["index"] == stream["index"] else "  "
        log(
            f"subtitle track {mark} {c['index']} {c['title']!r} "
            f"default={c['default']} dialogue_chars={c['dialogue_chars']}"
        )
    log(f"subtitles: stream {stream['index']}: {report['why']}")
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
    return info, feat, events, ranges, report


def cmd_build(args: argparse.Namespace) -> int:
    cfg = config_from(args)
    video, out = Path(args.video), Path(args.output)
    try:
        info, feat, events, ranges, sub_report = prepare(
            video, out, cfg, args.sub_track
        )
    except subs.SubtitleError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    seg = segment(feat, events, ranges, cfg)
    vs = next(s for s in info["streams"] if s.get("codec_type") == "video")
    h = round(cfg.full_width * vs["height"] / vs["width"] / 2) * 2
    ep = ep_mod.build(
        seg, cfg, title=video.stem, src_id=media.source_id(video), duration=feat.duration,
        size=(cfg.full_width, h), chapters=info.get("chapters", []), ranges=ranges,
        subtitle=sub_report,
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


def cmd_export(args: argparse.Namespace) -> int:
    res = export(Path(args.dir), Path(args.dest), noindex=not args.allow_index)
    log(f"export: {res}")
    return 0


def subs_path(out: Path) -> Path:
    meta = out / "subs.json"
    if meta.exists():
        idx = json.loads(meta.read_text())["index"]
        found = sorted(out.glob(f"subs.{idx}.*"))
        if found:
            return found[0]
    return next(out.glob("subs.*"))


def cmd_sheet(args: argparse.Namespace) -> int:
    from .debugsheet import contact_sheet

    cfg = config_from(args)
    out = Path(args.dir)
    ep = json.loads((out / "episode.json").read_text())
    feat = features.Features.load(out / "features.npz")
    events = subs.load_events(subs_path(out))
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
    b.add_argument(
        "--sub-track",
        type=int,
        help="ffprobe stream index of the subtitle track to use",
    )
    b.add_argument("--jobs", type=int, default=6, help="parallel media encodes")
    add_config_flags(b)
    b.set_defaults(fn=cmd_build)
    s = sub.add_parser("serve", help="serve a built directory (HTTP Range supported)")
    s.add_argument("dir")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(fn=cmd_serve)
    x = sub.add_parser(
        "export",
        help="copy a built episode to a static directory any web server can host",
    )
    x.add_argument("dir")
    x.add_argument("dest")
    x.add_argument(
        "--allow-index", action="store_true", help="omit the robots noindex meta tag"
    )
    x.set_defaults(fn=cmd_export)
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
