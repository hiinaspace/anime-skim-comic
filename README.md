# anime-skim-comic

Turn an anime episode into a page you can skim: the episode is cut into **beats**
(one block per narrative moment) made of looping **tiles**, with the subtitles
beside them. Dialogue ping-pong collapses into one beat; a long chase or fight
is split into several tiles; silent shots keep their own tiles. See
`docs/round1.md` for the design and `docs/perf-round1.md` for measurements.

Needs: Python 3.12+, [uv](https://docs.astral.sh/uv/), `ffmpeg`/`ffprobe` with
libx264, libwebp and aac. Everything runs on CPU. Source needs an embedded English
**text** subtitle track (ASS or SRT); image subtitles (PGS, VobSub) fail with a
clear message.

## Run it on any episode

```sh
uv sync
uv run anime-skim-comic build "/path/to/episode.mkv" -o out/myslug
uv run anime-skim-comic serve out/myslug        # http://127.0.0.1:8000/
uv run anime-skim-comic serve out               # several episodes: index page, each under /<slug>/
```

Subtitle track: among English text tracks, forced/signs/SDH-titled ones are skipped and the
one with the most dialogue wins (`subs.json` records the choice and the candidates).
Override with `build --sub-track <ffprobe stream index>`.

`build` is incremental. Stages and caches, all inside the output directory:

| stage | output |
| --- | --- |
| subtitles | `subs.ass` / `subs.srt` |
| proxy encode (854 wide H.264 + AAC) | `full.mp4` |
| features (8 fps tiny frames, hard cuts via PySceneDetect) | `features.npz` |
| segmentation | `episode.json` |
| media, keyed by content hash | `p/` posters, `c/` clips, `s/` flip sprite sheets |
| viewer | `index.html`, `app.js`, `style.css` |

Re-tune and re-segment in seconds, without decoding the source again and only
encoding tiles that are new:

```sh
uv run anime-skim-comic build EP.mkv -o out/myslug --only segment --angle-dist 0.2
uv run anime-skim-comic build EP.mkv -o out/myslug --novelty-dist 0.2   # then encode new tiles
uv run anime-skim-comic sheet out/myslug --start 240 --end 420 -o sheet.jpg  # debug contact sheet
```

Every threshold is a flag (`build --help`); defaults live in `config.py`.

## Viewer

URL parameters: `?layout=flow|beats|log|zoetrope`, `&play=focus|all|hover|off`,
`&motion=video|flip`, `&q=<search>`. `/` focuses the search bar (Ctrl+F is left to the
browser); results show in a side panel, hover plays, Enter/click/Up/Down jump the main view.
Browser tests: `tests/test_firefox.py` (Selenium + the snap Firefox, see `tools/ffx.py`). Click a tile or a line to open the
sticky player on `full.mp4`; Esc closes it. All text is real DOM text, so browser
find works anywhere; OP/ED are collapsed behind a toggle (and still found by find).

## Development

```sh
uv run pytest            # unit tests; the Playwright checks run against out/knk01 if built
uv run ruff check . && uv run ruff format --check . && uv run ty check
uv run python tools/perf.py out/knk01     # scripted-scroll performance bake-off
```

Media is never committed (`out/` is gitignored). Do not publish builds: they
contain source frames.

## Results so far (round 1)

| episode | shots | beats | tiles | exchange beats | novelty tiles |
| --- | --- | --- | --- | --- | --- |
| Kyoukai no Kanata 01 | 473 | 268 | 435 | 9 | 36 |
| Sanda 03 (HEVC, two English SRT tracks) | 345 | 245 | 432 | 8 | 103 |
| Sentai Dai Shikkaku 2nd 01 (25 ASS tracks) | 496 | 337 | 621 | 5 | 134 |

Clean KnK 01 build: 4 min 34 s, 100 MB in `out/`. OP/ED collapsing needs chapters named
OP/ED/Opening/Ending or karaoke/OP-ED styled subtitle events; neither Sanda nor Sentai
has them, so those get no collapsing.
