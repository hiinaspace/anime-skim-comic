"""Time and size of each media kind for one built episode, in a throwaway directory.

Usage: uv run python tools/encode_bench.py out/knk01 [sheet_quality ...]
"""

import json
import shutil
import sys
import time
from dataclasses import replace
from pathlib import Path

from anime_skim_comic import episode as ep_mod
from anime_skim_comic import media
from anime_skim_comic.config import Config

out = Path(sys.argv[1])
ep = json.loads((out / "episode.json").read_text())
cfg = Config(**ep["params"])
tiles = ep_mod.tiles_needing_media(ep)
qualities = [int(q) for q in sys.argv[2:]] or [cfg.sheet_quality]
tmp = out.parent / "bench_tmp"
for kind in ("poster", "clip", "sheet"):
    for q in qualities if kind == "sheet" else [None]:
        shutil.rmtree(tmp, ignore_errors=True)
        c = replace(cfg, sheet_quality=q) if q else cfg
        t0 = time.time()
        media.ensure_tiles(out / "full.mp4", tmp, tiles, c, 6, (kind,))
        dt = time.time() - t0
        d = {"poster": "p", "clip": "c", "sheet": "s"}[kind]
        mb = sum(f.stat().st_size for f in (tmp / d).glob("*")) / 1e6
        print(
            f"{kind}{'' if q is None else ' q' + str(q)}: {dt:.0f}s wall (6 workers), {mb:.1f} MB, {len(list((tmp / d).glob('*')))} files"
        )
shutil.rmtree(tmp, ignore_errors=True)
