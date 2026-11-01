"""Scripted-scroll performance bake-off. Usage: uv run python tools/perf.py out/knk01

Serves the build, then for each (layout, play, motion) scrolls through the whole
page at a fixed speed in a fresh Chrome and records frame times, long tasks,
renderer CPU/RSS and bytes transferred. Writes out/perf.json.
"""

import json
import shutil
import sys
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

from anime_skim_comic.server import make_server

SPEED = 1200  # px/s
MAX_S = 75

DRIVER = """
(speed, maxS) => new Promise(resolve => {
  const frames = [], longtasks = [];
  new PerformanceObserver(l => { for (const e of l.getEntries()) longtasks.push(e.duration) })
    .observe({type: 'longtask', buffered: true});
  const H = document.documentElement.scrollHeight - innerHeight;
  const dur = Math.min(maxS, H / speed);
  let t0 = null, last = null, peakVideos = 0, peakFlips = 0;
  window.__done = false;
  function step(now) {
    if (t0 === null) t0 = now;
    if (last !== null) frames.push(now - last);
    last = now;
    const p = Math.min(1, (now - t0) / 1000 / dur);
    scrollTo(0, p * H);
    peakVideos = Math.max(peakVideos, window.__asc.liveVideos());
    peakFlips = Math.max(peakFlips, window.__asc.liveFlips());
    if (p < 1) requestAnimationFrame(step);
    else { window.__done = true; resolve({frames, longtasks, dur, H, peakVideos, peakFlips, stats: window.__asc.stats}); }
  }
  requestAnimationFrame(step);
})
"""


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else 0.0


def rss_mb(pid):
    try:
        for ln in Path(f"/proc/{pid}/status").read_text().splitlines():
            if ln.startswith("VmRSS"):
                return int(ln.split()[1]) / 1024
    except OSError:
        pass
    return 0.0


def proc_cpu(browser_cdp):
    info = browser_cdp.send("SystemInfo.getProcessInfo")["processInfo"]
    return {p["id"]: (p["type"], p["cpuTime"]) for p in info}


def run_one(pw, base, layout, play, motion):
    kw = {"channel": "chrome"} if shutil.which("google-chrome") else {}
    browser = pw.chromium.launch(args=["--disable-gpu", "--no-first-run"], **kw)
    page = browser.new_page(viewport={"width": 1400, "height": 900})
    cdp = page.context.new_cdp_session(page)
    bcdp = browser.new_browser_cdp_session()
    cdp.send("Network.enable")
    received = {"bytes": 0, "reqs": 0}

    def fin(e):
        received["bytes"] += e.get("encodedDataLength", 0)
        received["reqs"] += 1

    cdp.on("Network.loadingFinished", fin)
    page.goto(f"{base}?layout={layout}&play={play}&motion={motion}")
    page.wait_for_function("window.__asc && window.__asc.ready")
    page.wait_for_timeout(1500)
    cpu0 = proc_cpu(bcdp)
    received.update(bytes=0, reqs=0)
    t0 = time.time()
    page.evaluate("window.__driverP = (" + DRIVER + ")(" + f"{SPEED},{MAX_S}); 0")
    peak_rss = 0.0
    renderer_pids = []
    while not page.evaluate("window.__done"):
        procs = proc_cpu(bcdp)
        renderer_pids = [pid for pid, (ty, _) in procs.items() if ty == "renderer"]
        peak_rss = max(peak_rss, sum(rss_mb(p) for p in renderer_pids))
        time.sleep(0.5)
    wall = time.time() - t0
    res = page.evaluate("window.__driverP")
    cpu1 = proc_cpu(bcdp)

    def used(kind):
        return sum(
            c1 - cpu0.get(pid, (kind, 0))[1]
            for pid, (ty, c1) in cpu1.items()
            if ty == kind
        )

    heap = cdp.send("Performance.getMetrics") if False else None
    out = {
        "layout": layout, "play": play, "motion": motion if layout != "zoetrope" else "-",
        "frames": len(res["frames"]),
        "frame_p50_ms": round(pct(res["frames"], 0.5), 1),
        "frame_p95_ms": round(pct(res["frames"], 0.95), 1),
        "frame_max_ms": round(max(res["frames"]), 1),
        "longtasks": len(res["longtasks"]),
        "longtask_total_ms": round(sum(res["longtasks"])),
        "renderer_cpu_pct": round(100 * used("renderer") / wall, 1),
        "gpu_proc_cpu_pct": round(100 * used("GPU") / wall, 1),
        "renderer_rss_peak_mb": round(peak_rss),
        "payload_mb": round(received["bytes"] / 1e6, 1),
        "requests": received["reqs"],
        "peak_live_videos": res["peakVideos"],
        "peak_live_flips": res["peakFlips"],
        "scroll_s": round(res["dur"]), "page_px": res["H"],
        "attach": res["stats"],
    }  # fmt: skip
    del heap
    browser.close()
    return out


def main():
    out = Path(sys.argv[1])
    srv = make_server(out, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/"
    combos = [
        ("flow", "focus", "flip"), ("flow", "all", "flip"),
        ("flow", "focus", "video"), ("flow", "all", "video"),
        ("beats", "focus", "flip"), ("beats", "all", "flip"),
        ("beats", "focus", "video"), ("beats", "all", "video"),
        ("zoetrope", "focus", "flip"), ("zoetrope", "all", "flip"),
        ("pages", "focus", "flip"), ("log", "focus", "flip"),
    ]  # fmt: skip
    if len(sys.argv) > 2:
        combos = [c for c in combos if ",".join(c) in sys.argv[2:]]
    results = []
    with sync_playwright() as pw:
        for c in combos:
            r = run_one(pw, base, *c)
            print(json.dumps(r), flush=True)
            results.append(r)
    (out.parent / "perf.json").write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
