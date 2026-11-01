# Round 1 performance bake-off

## Method

- Episode: Kyoukai no Kanata 01 (23:42), 268 beats, 435 beat tiles plus 473 per-shot
  log tiles (final default build; the table was re-run on it).
- Browser: system Google Chrome (H.264 capable), headless, launched through Playwright
  with `--disable-gpu`, 1400x900 viewport, fresh browser per run. **Software
  rendering, headless, on a busy dev host: absolute numbers are not representative of a
  desktop browser with a GPU.** rAF frame times are vsync-quantised (16.7 / 33.3 /
  50 ms steps), so p50/p95 only resolve "held 60 fps / dropped to 30 fps / worse".
- Script: `tools/perf.py`. Waits for load, then scrolls the whole page top to bottom at a fixed
  1200 px/s from a rAF loop (capped at 75 s), recording rAF deltas, `longtask` entries,
  CDP `SystemInfo.getProcessInfo` CPU time (renderer and GPU processes, whole run) and
  `/proc` RSS of renderer processes (peak of the sum, includes about 300 MB of idle
  renderer baseline), and encoded bytes from CDP `Network.loadingFinished`.
- Page heights differ per layout, so run lengths differ (beats 44 s, zoetrope only 7 s).
  CPU is a rate (percent of one core), so the zoetrope numbers are comparable but
  its payload (72 MB) comes from only seven seconds of scrolling at a faster
  tile-per-second pace and would grow with a longer scroll.
- Encode time is `tools/encode_bench.py`: 6 parallel ffmpeg processes, all 598 tiles,
  CPU only, source `full.mp4`.

## Results (KnK 01, headless software-rendered Chrome)

| layout | play | motion | frame p50 / p95 / max (ms) | long tasks (count, total ms) | renderer CPU % | GPU proc CPU % | renderer RSS peak MB | payload MB (requests) | peak live video / flip |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| beats | focus | flip | 16.7 / 16.7 / 66.7 | 1, 118 | 37 | 24 | 1040 | 18.8 (826) | 0 / 7 |
| beats | all | flip | 16.7 / 16.8 / 16.8 | 1, 91 | 38 | 32 | 1071 | 18.5 (821) | 0 / 26 |
| beats | focus | video | 16.7 / 16.8 / 50.1 | 1, 100 | 35 | 21 | 758 | 10.9 (826) | 7 / 0 |
| beats | all | video | 33.3 / 33.4 / 33.5 | 1, 90 | 33 | 15 | 772 | 10.3 (801) | 8 / 0 |
| zoetrope (control) | focus | - | 33.3 / 33.4 / 66.7 | 1, 54 | 156 | 17 | 1547 | 4.0 (1) | 0 / 0 |
| zoetrope (control) | all | - | 33.3 / 66.6 / 66.7 | 1, 51 | 243 | 25 | 1840 | 58.5 (1) | 0 / 0 |
| pages | focus | flip | 16.7 / 16.7 / 16.8 | 1, 87 | 35 | 28 | 1037 | 18.8 (827) | 0 / 7 |
| log | focus | flip | 16.7 / 16.8 / 16.8 | 1, 83 | 33 | 23 | 1028 | 21.7 (927) | 0 / 1 |

The single long task in every run is the initial page build (about 90-100 ms to create
the beat DOM), before scrolling starts.

Zoetrope payload is `full.mp4` range requests (counted as one request); `focus` read
little because the browser buffers lazily from a 2 s keyframe cadence.

## Encode cost (KnK 01, 6 workers, CPU only, 16-core host)

Clean full build (`anime-skim-comic build`, nothing cached): **4 min 34 s wall**.

| stage | wall | size |
| --- | --- | --- |
| `full.mp4` proxy (854 px, H.264 CRF 28 `-tune animation`, AAC 80k) | 117 s | 58.5 MB |
| features (8 fps tiny frames + PySceneDetect) | about 25 s | `features.npz` about 12 MB |
| segmentation | about 2 s | `episode.json` |
| all media (posters + clips + sheets, 1629 jobs) | 85 s | p 3.8 MB, c 11.3 MB, s 21.2 MB |

Per kind, measured separately on the earlier build (598 tiles, `tools/encode_bench.py`):
posters 14 s, `video` clips 23 s, `flip` sheets 27 s (sheet quality 60 / 45 / 30 gave 27.2 / 22.9 / 18.2 MB;
the default is now 45). Re-segmenting reuses cached media by hash and only encodes new tiles.

## Reading the numbers

- The zoetrope control costs 4 to 7 times the renderer CPU of either new backend and
  the most memory, with all of that decode work repeated per element; this reproduces
  why the old version died.
- `flip` held 60 fps frame pacing in all layouts, even in `play=all`. `video` dropped to
  30 fps in `play=all` under software rendering even with only 8 live elements: video
  decode and compositing show up in the frame budget, the sprite sheet animation does not.
- `flip` pays in bytes (about twice the clips) and in renderer memory (about 270 MB more
  at peak: decoded sheets are retained until the image is released). Neither number was
  a problem for the machine; both would matter on a phone, which is out of scope.
- Live element caps held: `video` never exceeded 8, `flip` peaked at 24 sheets in `all`.

## Recommendation

Default `motion=flip`, `play=focus` (already the default in the viewer). It gives the
steadiest frame pacing, no decoder instances at all, and works without an H.264 decoder
in the page. Keep `motion=video` available: it transfers half the bytes, which matters
if the page is ever served over a slow link. How representative: the relative ordering
(zoetrope much worse than both; flip steadier than video) is likely to carry over to a
GPU-composited desktop Chrome, but the absolute frame times do not, and the visual smoothness of
the sprite animation (6 fps steps) is a judgement for a real browser.

## Addendum: `flow` layout (default), same method and caveats

Added after the visual check showed `beats` still spent a full-width row per shot in
dialogue scenes. `flow` wraps the same beats left to right: 26,000 px against 52,700 px for `beats`
at 1400 wide. Scrolling covers tiles about twice as fast, which explains the higher CPU.

| layout | play | motion | frame p50 / p95 / max (ms) | renderer CPU % | RSS peak MB | payload MB | peak live video / flip |
| --- | --- | --- | --- | --- | --- | --- | --- |
| flow | focus | flip | 16.7 / 16.7 / 50 | 52 | 1029 | 18.5 | 0 / 7 |
| flow | all | flip | 16.7 / 16.8 / 16.8 | 57 | 1067 | 18.1 | 0 / 26 |
| flow | focus | video | 16.7 / 33.4 / 50.1 | 56 | 768 | 10.5 | 7 / 0 |
| flow | all | video | 33.3 / 33.4 / 33.5 | 42 | 749 | 7.9 | 8 / 0 |
| zoetrope (control) | all | - | 33.3 / 66.6 / 66.7 | 224 | 1851 | 58.5 in 7 s | - |

`flow` + `flip` keeps its frame times with everything in view animating and with no live
decoders, so `play=all` is viable with that backend.

## Note after round 2

`pages` no longer exists, so its rows above are history. The bake-off was not re-run in full after
round 2's playback changes. `flow`/`focus`/`video` (now the default) re-measured the same in headless Chrome:
16.7 / 33.4 / 50.1 ms, 50% renderer CPU, 765 MB RSS. No Firefox performance numbers exist.
