# Round 2 design

Round 1 passed the owner's check: easier than scrubbing in mpv, and `flow`/`beats` beat the
zoetrope for skimming. This round fixes what the owner hit using it, in Firefox.

**Owner-judged property.** In Firefox: the tile under the mouse always starts looping promptly,
including the first hover and with no scrolling needed. The centre row plays without scrolling
past and back. A search bar shows compact results with thumbnails and context, hovering a
result plays it, and clicking one lands on that moment in the main view. KILL la KILL 01 and
Edgerunners 2 01 are both browsable and segment sensibly.

## 1. Firefox playback bug

Owner's report, on real Firefox with `motion=video`: videos don't start until you scroll past and
back. The zoetrope layout mostly doesn't play and stays black.

Reproduce it in real Firefox before changing anything, and state the cause. Don't patch on a
guess. Round 1 only ever ran Chromium, so its tests can't catch this; extend the tests to run on
Firefox. Things worth instrumenting in `attachMotion`/`refresh`: the swallowed `play()` rejection
(`.catch(() => {})` hides why), `refresh` only re-running on scroll and intersection events so a failed
start never retries, `VIDEO_CAP` leaving tiles permanently unstarted when earlier ones hold
slots, and detach/attach churn. For the zoetrope: `currentTime` assignment before metadata and
`preload` handling.

Playback needs to be robust whatever the cause: retry a failed or stalled start, and don't swallow
errors silently (count them in `__asc.stats`). The poster stays visible under a video until it has
frames, so a tile is never black.

## 2. Motion modes

- Default `motion=video`. Keep `motion=flip` as the reduced option.
- Add `play=hover`: everything is paused on its poster except the tile under the mouse.
- Hover wins in every mode. The hovered tile starts immediately, evicting the live video furthest
  from it if the cap is reached.
- Default stays `play=focus`, or `play=hover` when `prefers-reduced-motion` is set.

## 3. Search view

A separate search bar in the top bar, next to the toggles. **Never intercept Ctrl+F.** Native
find must keep working exactly as now. `/` focuses the bar when no input has focus.

- Results appear in a compact, independently scrolling side panel that stays open while the main
  view moves, so you can step through hits and watch the main view follow.
- One row per matching event: small thumbnail (the poster of the tile covering that time), timestamp,
  the matched line with the match highlighted, one line of context before and after in a
  quieter style, and a kind tag for signs and songs. A hit count at the top.
- Matching is client-side over dialogue, signs and songs: case-insensitive, punctuation and
  diacritics folded, all words must match, double quotes for a phrase. Results update as you type.
- Hovering a row plays that tile's clip in its thumbnail, using the same capped video machinery.
- Click or Enter jumps the main view to that moment: scroll to the beat, flash the line, leave the
  panel open. Up and Down step through results, Esc closes the panel and returns focus. Jumps into
  collapsed OP/ED sections open them first.
- `?q=` restores a search, and jumps update the URL hash, so positions can be linked.
- Works in `flow`, `beats` and `log`, and in `zoetrope` by jumping to the cell at that time.

Before building it, read how the owner's other search projects present results, for familiar
conventions: `~/code/matrix-search` (`/`, arrows, Enter, context pane, highlighted hits) and
`~/code/vrg-archive`. Take conventions, not code or frameworks. The viewer stays vanilla with no
build step.

## 4. Drop `pages`

Remove the layout, its CSS, the `dir` param, and its tests and perf combos. Leave `log` and `zoetrope`.

## 5. New episodes

Full builds, browsable in the viewer. Replace Sanda and Sentai as the generality set:

- KILL la KILL 01: x265, Opus, two English ASS tracks (Crunchyroll, FFF), chapters
  Prologue/Episode/Ending/Preview. Different studio style: fast cuts, flashes, heavy typography.
- Cyberpunk Edgerunners 2 01: HEVC, EAC3, about 28 min, two English tracks both titled
  `English_[NF]`, no chapters.

English only. Track choice must stop being "first match": among English text tracks, skip forced
and signs-only tracks and prefer the one with the most dialogue. Report which it chose and
why, and add `--sub-track <n>` as an override. Check whether one of each pair is an SDH/forced track.

Serve several episodes from one root: `serve out` lists episode directories on an index page, and each
episode lives under its slug. A single-episode `serve out/knk01` keeps working. Cache headers and
media paths must work under the prefix.

Read the contact sheets for both new episodes and judge the segmentation by eye: do fast cuts,
flashes and typography cards behave, does the action split, are fades and strobing over-split.
Tune thresholds only if a default is clearly wrong across episodes, and recheck KnK 01 after any
change. Report what you changed and what you left alone.
