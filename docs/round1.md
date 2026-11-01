# Round 1 design

**Owner-judged property.** With only the page open, the owner finds five remembered
moments from Kyoukai no Kanata ep 1 faster than scrubbing in mpv, scrolling re-tells
the episode including what silent shots show, and the page stays smooth with no
repeated decoding of off-screen video.

Priorities: skimming over aesthetics. No speech balloons, no diarization. Desktop
browser only. English subtitles only. The tool must run on any episode with embedded
subtitles, not just this one.

## Why earlier versions failed (owner's words, paraphrased)

- The zoetrope (many `<video>` elements seeking one file) decodes the video over and
  over. Performance is what killed it.
- The 2022 scene-detect-and-loop version performed better, but plain shot detection
  was the wrong unit. It made too many cuts when dialogue flips between people, and
  too few when specific actions happen in a longer scene, which should have been
  condensed into several panels like the zoetrope.
- Silent shots matter: they sometimes carry the information of a scene, so they can't
  be ranked by subtitle count or dropped.

## The unit: beats and tiles

```
episode -> beats -> tiles
beat: time range, dialogue lines[], signs[], tiles[], kind
tile: time range (what it animates), poster time, angle id, covered shot ids[]
```

A beat is one block on the page. A tile is one image or loop within it. Shots are an
intermediate analysis result, never the page unit (except in the `log` baseline).

Segmentation, all driven by a cached per-frame feature file so re-segmenting takes
seconds and never re-decodes the source:

1. **Features.** Sample the episode at about 8 fps at low resolution. Store a coarse
   colour grid and a small greyscale thumbnail per frame. Hard cuts come from
   PySceneDetect.
2. **Angle clusters.** Within a sliding window (about 60 s), give shots with similar
   signatures the same angle id. Two shots of the same person from the same camera
   setup should match despite lip flap and small movement.
3. **Merge exchanges (too many cuts).** A run of at least 3 shots using at most 3
   angles and alternating among them becomes one beat, with one tile per distinct angle
   plus extra tiles only where an angle changes substantially. All its lines are listed
   together.
4. **Split on novelty (too few cuts).** Walk through each shot accumulating visual
   distance from the current tile's anchor frame. Start a new tile when it passes a
   threshold, with a minimum spacing. Mouth movement alone must not trigger this; a
   person running, a transformation or a fight must. Long action becomes several tiles
   in one beat, the condensed multipanel view.
5. **Montages.** Consecutive very short distinct shots (under about 1 s) group into one
   beat with several small tiles.
6. **Silent shots.** Tile size depends on visual novelty and duration, not on line
   count. A silent, novel shot gets a normal-sized tile. Only true repeats of an angle
   already in the beat shrink or collapse.

Invariants, checked by tests and printed by the build:

- Every shot is covered by a tile or recorded as a repeat of an angle tile in its beat.
- Beats are contiguous and cover the whole episode.
- Every dialogue line is in exactly one beat.

All thresholds are named in one config object and exposed as CLI flags. Do not tune them
to one episode's quirks.

## Pipeline

CLI: `anime-skim-comic build <video> -o out/<slug>`, `anime-skim-comic serve out/<slug>`,
plus `--only segment` to re-run segmentation and page data from cached features.

Stages are incremental. Media is keyed by hash of (source, start, end, encode settings),
so re-segmenting only encodes new tiles.

Subtitles, generic across releases:

- Pick the English track (language tag, then default flag, then first text track). If
  only image subtitles (PGS, VobSub) exist, fail with a clear message. Support ASS and SRT.
- Strip ASS override tags. Classify events as dialogue, sign, or song. Do not hardcode
  style names: karaoke tags or OP/ED style names mean song, `\pos`/`\move` or signs-like
  style names mean sign, and otherwise the plain style carrying most text is dialogue.
  Multi-Subs releases may have Default plus many other styles. Deduplicate layered
  typesetting, and drop drawing commands (`\p1`).
- OP/ED ranges come from chapter names when present, otherwise from song-event timing.
  If neither exists, there is simply no collapsing.

Decode must work with HEVC, 10-bit and H.264 sources. Use CPU decode and encode only:
the dev host's iGPU drives the desktop and long compute submissions reset it.

Outputs in `out/<slug>/`: `episode.json`, `features.npz`, posters, motion media,
`full.mp4` (about 854 wide, H.264 8-bit, AAC, keyframe about every 2 s), and the static
viewer files. No media in Git.

## Viewer

Static HTML, CSS and vanilla JS. No build step. Toggles via URL parameters, as in the old
`view.js`, plus a small visible toggle bar.

- `?layout=beats|pages|log|zoetrope`
  - `beats` (primary): vertical flow. Each beat is a row of tiles with its text beside it
    (timestamp, lines, signs in a quieter style).
  - `pages`: the same beats packed into manga-like fixed pages using a CSS grid, with
    gutters and caption boxes on or adjacent to panels. Reading direction left to right,
    `?dir=rtl` flips it. Plain captions only, no balloons.
  - `log`: rebuild of the 2022 version: one row per raw shot, loop beside subtitles.
    The baseline.
  - `zoetrope`: the old `/mnt/www/zoetrope/view.js` mechanism on `full.mp4` with a subtitle
    strip under each tile. The control, including its performance.
- `?play=focus|all|off`: `focus` (default) animates only the beat nearest the viewport
  centre, everything else shows posters. `all` animates everything in view. `off` is stills.
- `?motion=flip|video`: the performance bake-off, see below.
- Clicking a tile or line opens one shared sticky player on `full.mp4` at that time with
  sound. Escape closes it. There is only ever one audio-capable decoder.

Text and search:

- All text is real DOM text, present at load, so browser find works at any scroll position
  regardless of what has been loaded.
- OP and ED sections use `hidden="until-found"` with a toggle.
- Every block reserves its size up front (aspect ratios from `episode.json`) so nothing
  shifts when media loads or find jumps.
- Posters use lazy loading.

## Performance bake-off

This is the main technical question of the round, since performance killed the old
version. Two motion backends, same page:

- `video`: one small silent H.264 clip per tile, attached only while the tile is near
  the viewport and playing, with `src` released when it leaves, under a hard cap on
  live elements.
- `flip`: one sprite sheet per tile (WebP, low fps, about 6, on small frames), animated
  with CSS `steps()` or by swapping `background-position`. It decodes once and then
  costs no codec work, and released when it's far from the viewport.

Measure both, plus the `zoetrope` control, on the dev host with a scripted scroll through the
episode, at each of `play=focus` and `play=all`: rAF frame-time p50 and p95, long tasks,
renderer CPU and renderer memory, total payload per episode, and encode time. Write results
to `docs/perf-round1.md` with the method and browser used. Recommend a default from the
numbers. Headless software-rendered numbers are not representative of absolute performance:
label them as such.

## Tests and checks (before anyone looks at it)

- Unit tests for subtitle classification, line assignment, the exchange merge and novelty
  split using synthetic inputs.
- Invariant checks over real `episode.json`.
- Playwright on the served page: every dialogue line findable with `window.find`, no
  layout shift on a find jump, live video elements stay under the cap, and no console errors.

## Generality check

Besides KnK 01, run at least the segmentation and page stages on two other sources with
different encodes and subtitle structures and report the numbers:

- `/mnt/pool/transmission/anime/[EMBER] Sanda - 03.mkv` (HEVC)
- `/mnt/pool/transmission/anime/[Erai-raws] Sentai Dai Shikkaku 2nd Season - 01 [1080p DSNP WEB-DL AVC AAC][MultiSub][04D1735D].mkv` (multi-sub)

Fail gracefully rather than guess when tracks don't fit.

## Change after the first visual check

`flow` (`?layout=flow`, the default) wraps beats left to right, with text under the tiles and
`?tile=<px>` setting the tile width. In dialogue scenes made of distinct camera setups, exchange
merging barely applies, so `beats` still spent a full-width row per shot. Wrapping gives those
scenes the density without dropping any shots. In `focus` mode a whole row animates.
