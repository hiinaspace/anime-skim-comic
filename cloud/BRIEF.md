# Stop picking near-black posters

For an agent on a fresh Linux machine.

Every tile gets a still poster, taken from the middle of its time range (`Tile.poster` in `src/anime_skim_comic/segment.py`, and the separate per-shot midpoint in `src/anime_skim_comic/episode.py`). When the middle falls in a fade, the poster is almost black. One real episode had 14 such tiles out of 492.

## Done when

- A tile or shot whose midpoint is near-black takes its poster from the nearest clearly brighter moment inside its own range. The cached features (`features.npz`, 8 small frames a second) already hold what is needed, so don't decode the video again.
- A range that is dark throughout keeps its midpoint. So does every tile whose midpoint is not near-black: existing posters are cached by time, and they must not change for no reason.
- A dark night scene that is still readable is not treated as a fade. Say how you chose the threshold, and make it a `Config` value like the others.
- Unit tests cover: fade in, fade out, dip to black in the middle, all black, a dark but readable scene, a normal scene, and a one-frame range.
- One end-to-end check: make a short clip with `ffmpeg` (test patterns with fades and a small text subtitle track), run `build` on `main` and on your branch, and compare the brightness of the posters.
- `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .` and `uv run ty check` pass, or fail exactly as they do on `main`. Browser tests that need a built episode or Firefox may skip.

`ffmpeg` needs libx264, libwebp and aac. Use only clips you generate; fetch no video.

## Working rules

- This is one task on one machine: start no other sessions or subagents. Aim to finish within an hour; at 90 minutes, push what works and report.
- Start your work from `origin/main`, not from the branch this brief is on, and leave this file out of your commits.
- Push early and after each working step, to the branch this session was given (never `main`). Anything unpushed is lost when the machine goes away. Don't open a pull request.
- Commit as `Hiina <hiina@hiina.space>` (set `user.name` and `user.email` in this clone), and end each message with `Assisted-by: Claude:<your model id>`. No `Signed-off-by`.
- If the network policy blocks something, report the host and what it was for. Don't work around the policy.

## Report, in the final message

1. The branch and commit, and what changed in two or three sentences.
2. The exact check commands and their results, including checks that failed or were skipped, and why.
3. About the machine: minutes from start to the first passing test run, total minutes, what had to be installed, hosts that were blocked, peak disk use.
4. What was not checked.
