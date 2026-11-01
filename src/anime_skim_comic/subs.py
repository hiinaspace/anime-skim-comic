"""Subtitle extraction, ASS/SRT parsing and event classification."""

from __future__ import annotations

import difflib
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

IMAGE_CODECS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub"}
ENGLISH = {"eng", "en", "english", "en-us", "en-gb"}

KARAOKE = re.compile(r"\\(?:k|kf|ko|K)\d")
POS = re.compile(r"\\(?:pos|move)\s*\(")
MOVE = re.compile(r"\\move\s*\(")
DRAWING = re.compile(r"\\p[1-9]")
TAGS = re.compile(r"\{[^}]*\}")
SONG_STYLE = re.compile(
    r"(^|[^a-z])(op|ed)([^a-z]|$)|romaji|kanji|karaoke|lyric|song|theme|opening|ending",
    re.IGNORECASE,
)
SIGN_STYLE = re.compile(
    r"sign|title|note|credit|eyecatch|screen|caption|text on", re.IGNORECASE
)


class SubtitleError(Exception):
    pass


@dataclass
class Event:
    start: float
    end: float
    text: str
    style: str = ""
    kind: str = "dialogue"  # dialogue | sign | song

    def as_dict(self) -> dict:
        return {
            "start": round(self.start, 3),
            "end": round(self.end, 3),
            "text": self.text,
            "kind": self.kind,
        }


# ---------------------------------------------------------------- extraction


def probe_streams(video: Path) -> dict:
    import json

    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_streams",
            "-show_chapters",
            "-show_format",
            str(video),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return json.loads(out)


def _lang(s: dict) -> str:
    return (s.get("tags", {}).get("language") or "").lower()


def _title(s: dict) -> str:
    return (s.get("tags", {}).get("title") or "").lower()


def is_flagged_aux(s: dict) -> bool:
    """Forced / signs-and-songs / SDH / commentary tracks, by disposition or title."""
    t = _title(s)
    forced = bool(s.get("disposition", {}).get("forced"))
    return forced or any(
        w in t for w in ("sign", "song", "forced", "sdh", "commentary")
    )


def english_text_streams(streams: list[dict]) -> list[dict]:
    """English text subtitle streams, in file order. Raises SubtitleError if none."""
    subs = [s for s in streams if s.get("codec_type") == "subtitle"]
    if not subs:
        raise SubtitleError("no subtitle streams in the file")
    english = [s for s in subs if _lang(s) in ENGLISH] or [
        s for s in subs if "english" in _title(s)
    ]
    pool = english or subs  # no language tags at all: fall back to everything
    text = [s for s in pool if s.get("codec_name") not in IMAGE_CODECS]
    if not text:
        names = sorted({s.get("codec_name", "?") for s in pool})
        raise SubtitleError(
            f"only image subtitles found ({', '.join(names)}); "
            "OCR is not supported, need a text (ASS/SRT) track"
        )
    if not english and len({_lang(s) for s in subs} - {""}) > 0:
        raise SubtitleError(
            f"no English subtitle track (languages: {sorted({_lang(s) for s in subs})})"
        )
    return text


def pick_subtitle_stream(
    streams: list[dict], dialogue_chars: dict[int, int] | None = None
) -> dict:
    """Choose among English text tracks.

    Tracks flagged forced/signs/songs/SDH are skipped unless nothing else is left.
    Among the rest, the one with the most dialogue text wins (``dialogue_chars`` maps
    stream index to the characters of dialogue-classified events). Without counts
    (single candidate, or none supplied) fall back to default flag then file order.
    """
    text = english_text_streams(streams)
    pool = [s for s in text if not is_flagged_aux(s)] or text
    if dialogue_chars:
        best = max(dialogue_chars.get(s["index"], 0) for s in pool)
        # a track with a fraction of the dialogue is a signs/forced track in disguise
        pool = [
            s for s in pool if dialogue_chars.get(s["index"], 0) >= 0.3 * best
        ] or pool
        return max(
            pool,
            key=lambda s: (dialogue_chars.get(s["index"], 0), -s["index"]),
        )
    default = [s for s in pool if s.get("disposition", {}).get("default")]
    return (default or pool)[0]


def sub_ext(stream: dict) -> str:
    return "ass" if stream.get("codec_name") in ("ass", "ssa") else "srt"


def extract_subtitles(
    video: Path, streams: list[dict], dest_dir: Path
) -> dict[int, Path]:
    """Extract text tracks to subs.<stream>.<ext> in one demux pass; cached."""
    paths = {s["index"]: dest_dir / f"subs.{s['index']}.{sub_ext(s)}" for s in streams}
    todo = [s for s in streams if not paths[s["index"]].exists()]
    if todo:
        cmd = ["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(video)]
        tmps = []
        for s in todo:
            ext = sub_ext(s)
            tmp = paths[s["index"]].with_name("tmp_" + paths[s["index"]].name)
            tmps.append((tmp, paths[s["index"]]))
            cmd += ["-map", f"0:{s['index']}", "-c:s", ext, "-f", ext, str(tmp)]
        subprocess.run(cmd, check=True)
        for tmp, dest in tmps:
            tmp.rename(dest)
    return paths


def dialogue_chars(path: Path) -> int:
    return sum(len(e.text) for e in load_events(path) if e.kind == "dialogue")


# ------------------------------------------------------------------- parsing


def parse_time(s: str) -> float:
    s = s.strip().replace(",", ".")
    h, m, sec = s.split(":")
    return int(h) * 3600 + int(m) * 60 + float(sec)


@dataclass
class RawEvent:
    start: float
    end: float
    style: str
    raw: str


def parse_ass(text: str) -> list[RawEvent]:
    out: list[RawEvent] = []
    fmt: list[str] = []
    in_events = False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            in_events = line.lower() == "[events]"
            continue
        if not in_events:
            continue
        if line.lower().startswith("format:"):
            fmt = [f.strip().lower() for f in line.split(":", 1)[1].split(",")]
        elif line.lower().startswith("dialogue:") and fmt:
            parts = line.split(":", 1)[1].lstrip().split(",", len(fmt) - 1)
            if len(parts) < len(fmt):
                continue
            row = dict(zip(fmt, parts))
            try:
                out.append(
                    RawEvent(
                        parse_time(row["start"]),
                        parse_time(row["end"]),
                        row.get("style", "").strip(),
                        row["text"],
                    )
                )
            except (KeyError, ValueError):
                continue
    return out


SRT_TIME = re.compile(r"(\d+:\d+:\d+[,.]\d+)\s*-->\s*(\d+:\d+:\d+[,.]\d+)")


def parse_srt(text: str) -> list[RawEvent]:
    out = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
        lines = block.strip().split("\n")
        for i, ln in enumerate(lines):
            m = SRT_TIME.search(ln)
            if m:
                body = "\\N".join(lines[i + 1 :])
                out.append(RawEvent(parse_time(m[1]), parse_time(m[2]), "", body))
                break
    return out


def clean_text(raw: str) -> str:
    t = TAGS.sub("", raw)
    t = re.sub(r"</?[a-zA-Z][^>]*>", "", t)  # srt html-ish tags
    t = t.replace("\\N", " ").replace("\\n", " ").replace("\\h", " ")
    return re.sub(r"\s+", " ", t).strip()


# ------------------------------------------------------------ classification


def classify(raws: list[RawEvent]) -> list[Event]:
    """Classify events without hardcoded style names.

    song: karaoke tags, or OP/ED/romaji/kanji style names.
    sign: \\move, or \\pos in a non-dominant style, or sign-like style names.
    dialogue: everything else; the dominant plain style always counts.
    """
    usable = [r for r in raws if not DRAWING.search(r.raw) and clean_text(r.raw)]
    weight: dict[str, int] = {}
    for r in usable:
        if KARAOKE.search(r.raw) or SONG_STYLE.search(r.style):
            continue
        weight[r.style] = weight.get(r.style, 0) + len(clean_text(r.raw))
    dominant = max(weight, key=lambda k: weight[k]) if weight else ""

    events = []
    for r in usable:
        text = clean_text(r.raw)
        if KARAOKE.search(r.raw) or SONG_STYLE.search(r.style):
            kind = "song"
        elif MOVE.search(r.raw):
            kind = "sign"
        elif r.style == dominant:
            kind = "dialogue"
        elif SIGN_STYLE.search(r.style) or POS.search(r.raw):
            kind = "sign"
        else:
            kind = "dialogue"
        events.append(Event(r.start, r.end, text, r.style, kind))
    return dedupe(events)


def dedupe(events: list[Event]) -> list[Event]:
    """Drop layered duplicates; fold sign fragments into the longest overlapping sign."""
    events = sorted(events, key=lambda e: (e.start, e.end, e.text))
    out: list[Event] = []
    seen = set()
    for e in events:
        key = (e.kind, e.text, round(e.start, 2), round(e.end, 2))
        if key in seen:
            continue
        seen.add(key)
        out.append(e)
    # a sign whose text is contained in an overlapping sign is a fragment
    signs = [e for e in out if e.kind == "sign"]
    drop = set()
    for i, a in enumerate(signs):
        for b in signs:
            if a is b or id(b) in drop:
                continue
            overlap = min(a.end, b.end) - max(a.start, b.start)
            if (
                overlap > 0
                and len(a.text) < len(b.text)
                and a.text.lower() in b.text.lower()
            ):
                drop.add(id(a))
                break
    # same-text (or near-identical) events in abutting windows become one: typeset
    # fragments of an animated sign, or dialogue split across layers
    res: list[Event] = []
    open_by_kind: dict[str, list[Event]] = {}
    for e in out:
        if id(e) in drop:
            continue
        merged = False
        for prev in open_by_kind.get(e.kind, []):
            if e.start <= prev.end + 0.15 and _similar(e.text, prev.text, e.kind):
                prev.end = max(prev.end, e.end)
                if len(e.text) > len(prev.text):
                    prev.text = e.text
                merged = True
                break
        if not merged:
            res.append(e)
            if e.kind != "song":
                open_by_kind.setdefault(e.kind, []).append(e)
                open_by_kind[e.kind] = [
                    x for x in open_by_kind[e.kind] if x.end >= e.start - 0.15
                ]
    return res


def _similar(a: str, b: str, kind: str) -> bool:
    if a == b:
        return True
    return kind == "sign" and difflib.SequenceMatcher(None, a, b).ratio() >= 0.9


def load_events(path: Path) -> list[Event]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    raws = parse_ass(text) if path.suffix == ".ass" else parse_srt(text)
    return classify(raws)


# --------------------------------------------------------------- song ranges

SONG_CHAPTER = re.compile(r"^\s*(op|ed|opening|ending|op\d*|ed\d*)\b", re.IGNORECASE)


def song_ranges(
    chapters: list[dict], events: list[Event]
) -> list[tuple[float, float, str]]:
    """OP/ED ranges from chapter names, else from clusters of song events."""
    ranges = []
    for c in chapters:
        name = (c.get("tags", {}).get("title") or "").strip()
        if SONG_CHAPTER.match(name):
            ranges.append((float(c["start_time"]), float(c["end_time"]), name))
    if ranges:
        return ranges
    songs = sorted((e for e in events if e.kind == "song"), key=lambda e: e.start)
    cluster: list[Event] = []
    for e in songs + [None]:
        if e is not None and (not cluster or e.start - cluster[-1].end < 10):
            cluster.append(e)
            continue
        if cluster and cluster[-1].end - cluster[0].start >= 30:
            ranges.append((cluster[0].start, cluster[-1].end, "song"))
        cluster = [e] if e is not None else []
    return ranges
