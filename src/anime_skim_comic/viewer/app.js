"use strict";
// Anime skim comic viewer. No build step. URL params:
//   layout=flow|beats|pages|log|zoetrope  tile=<px>  play=focus|all|off  motion=flip|video  dir=ltr|rtl
const P = new URLSearchParams(location.search);
const opt = {
  layout: P.get("layout") || "flow",
  play: P.get("play") || "focus",
  motion: P.get("motion") || "flip",
  dir: P.get("dir") || "ltr",
};
const VIDEO_CAP = 8; // hard cap on live motion <video> elements
const $ = (sel, root = document) => root.querySelector(sel);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
};
const mmss = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;

let EP = null;
const unitEls = new Set(); // elements that group tiles (beat / page row / log row / zoetrope cell)
const visible = new Set(); // units currently intersecting the viewport (+margin)
const stats = { videoAttach: 0, flipAttach: 0 };

// ------------------------------------------------------------------ player
const playerBox = $("#player");
const playerVideo = $("#player-video");
function openPlayer(t) {
  playerBox.hidden = false;
  playerVideo.preload = "auto";
  const seek = () => {
    playerVideo.currentTime = Math.max(0, t - 0.2);
    playerVideo.play().catch(() => {});
  };
  if (!playerVideo.getAttribute("src")) {
    playerVideo.src = EP.video.src;
    playerVideo.addEventListener("loadedmetadata", seek, { once: true });
  } else seek();
}
function closePlayer() {
  playerVideo.pause();
  playerVideo.removeAttribute("src");
  playerVideo.load();
  playerBox.hidden = true;
}
$("#player-close").addEventListener("click", closePlayer);
addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !playerBox.hidden) closePlayer();
});

// ------------------------------------------------------------------- tiles
function makeTile(t, cls) {
  const fig = el("figure", `tile ${cls || t.size || "m"}`);
  fig.style.aspectRatio = `${EP.video.w} / ${EP.video.h}`;
  const img = el("img", "poster");
  img.loading = "lazy";
  img.decoding = "async";
  img.alt = "";
  img.width = EP.video.w;
  img.height = EP.video.h;
  img.src = t.poster;
  fig.append(img);
  fig.append(el("span", "ts", mmss(t.start)));
  fig._tile = t;
  fig.addEventListener("click", () => openPlayer(t.start));
  return fig;
}

function attachMotion(fig) {
  const t = fig._tile;
  if (fig._m) return;
  if (opt.motion === "video") {
    if (liveVideos() >= VIDEO_CAP) return;
    const v = document.createElement("video");
    v.muted = true;
    v.loop = true;
    v.playsInline = true;
    v.preload = "auto";
    v.src = t.clip;
    fig.append(v);
    v.play().catch(() => {});
    fig._m = v;
    stats.videoAttach++;
  } else {
    if (t.frames < 2) return;
    const box = el("div", "flip");
    box.style.setProperty("--n", t.frames);
    box.style.setProperty("--dur", `${t.frames / EP.motion.flip_fps}s`);
    const img = new Image();
    img.decoding = "async";
    img.alt = "";
    img.src = t.sheet;
    box.append(img);
    fig.append(box);
    fig._m = box;
    stats.flipAttach++;
  }
}
function detachMotion(fig) {
  const m = fig._m;
  if (!m) return;
  if (m.tagName === "VIDEO") {
    m.pause();
    m.removeAttribute("src");
    m.load();
  } else {
    const img = $("img", m);
    if (img) img.removeAttribute("src");
  }
  m.remove();
  fig._m = null;
}
const liveVideos = () => document.querySelectorAll(".tile video").length;
const liveFlips = () => document.querySelectorAll(".tile .flip").length;

// ------------------------------------------------------ activation policy
const io = new IntersectionObserver(
  (entries) => {
    for (const e of entries) (e.isIntersecting ? visible.add(e.target) : visible.delete(e.target));
    schedule();
  },
  { rootMargin: "0px" },
);
function registerUnit(u) {
  unitEls.add(u);
  io.observe(u);
}
let scheduled = false;
function schedule() {
  if (scheduled) return;
  scheduled = true;
  requestAnimationFrame(() => {
    scheduled = false;
    refresh();
  });
}
addEventListener("scroll", schedule, { passive: true });
addEventListener("resize", schedule);

let focused = [];
function refresh() {
  const mid = innerHeight / 2;
  let desired = [];
  if (opt.play !== "off" && opt.layout !== "zoetrope") {
    const vis = [...visible];
    if (opt.play === "focus") {
      // Every unit tied for nearest the centre line animates: in flow that's a whole row.
      let best = [], bd = Infinity;
      for (const u of vis) {
        const r = u.getBoundingClientRect();
        const d = r.top <= mid && r.bottom >= mid ? 0 : Math.min(Math.abs(r.top - mid), Math.abs(r.bottom - mid));
        if (d < bd - 1) { bd = d; best = [u]; } else if (d <= bd + 1) best.push(u);
      }
      for (const u of best) desired.push(...u.querySelectorAll(".tile"));
      for (const u of focused) if (!best.includes(u)) u.classList.remove("in-focus");
      for (const u of best) u.classList.add("in-focus");
      focused = best;
    } else {
      for (const u of vis) desired.push(...u.querySelectorAll(".tile"));
    }
  }
  const want = new Set(desired);
  for (const u of unitEls) for (const f of u.querySelectorAll(".tile")) if (f._m && !want.has(f)) detachMotion(f);
  desired.sort((a, b) => Math.abs(a.getBoundingClientRect().top - mid) - Math.abs(b.getBoundingClientRect().top - mid));
  for (const f of desired) attachMotion(f);
  zoetropeRefresh();
}

// -------------------------------------------------------------- text blocks
function eventNode(e, inPage) {
  const p = el("p", e.kind === "dialogue" ? "line" : e.kind);
  if (e.kind === "dialogue") {
    p.append(el("time", "", mmss(e.start)), document.createTextNode(e.text));
    p.addEventListener("click", () => openPlayer(e.start));
  } else p.textContent = e.text;
  p.dataset.t = e.start;
  return p;
}
function textFor(ids) {
  const box = el("div", "text");
  for (const id of ids) box.append(eventNode(EP.events[id]));
  return box;
}

// ------------------------------------------------------------------ layouts
function beatNode(b) {
  const sec = el("section", `beat unit kind-${b.kind}`);
  sec.id = `b${b.id}`;
  const meta = el("div", "meta");
  const a = el("a", "", mmss(b.start));
  a.href = `#b${b.id}`;
  meta.append(a, document.createTextNode(b.kind));
  const tiles = el("div", "tiles");
  for (const t of b.tiles) tiles.append(makeTile(t));
  sec.append(meta, tiles, textFor(b.events));
  registerUnit(sec);
  return sec;
}

// consecutive beats of the same section; OP/ED runs are collapsible
function runs(beats) {
  const out = [];
  for (const b of beats) {
    const last = out[out.length - 1];
    if (last && last.section === b.section) last.beats.push(b);
    else out.push({ section: b.section, beats: [b] });
  }
  return out;
}
function sectionNode(run, render) {
  const frag = document.createDocumentFragment();
  if (run.section === "main") {
    for (const n of render(run.beats)) frag.append(n);
    return frag;
  }
  const bar = el("div", "songbar");
  const btn = el("button", "", "show");
  btn.type = "button";
  bar.append(btn, document.createTextNode(`${run.section.toUpperCase()} ${mmss(run.beats[0].start)}–${mmss(run.beats.at(-1).end)}`));
  const wrap = el("div", "songwrap");
  wrap.setAttribute("hidden", "until-found");
  for (const n of render(run.beats)) wrap.append(n);
  btn.addEventListener("click", () => {
    if (wrap.hidden) { wrap.hidden = false; btn.textContent = "hide"; } else { wrap.setAttribute("hidden", "until-found"); btn.textContent = "show"; }
    schedule();
  });
  wrap.addEventListener("beforematch", () => { btn.textContent = "hide"; schedule(); });
  frag.append(bar, wrap);
  return frag;
}

function renderBeats(app) {
  for (const r of runs(EP.beats)) app.append(sectionNode(r, (bs) => bs.map(beatNode)));
}

// Same beats as renderBeats, wrapped left to right so a conversation reads as a strip.
function renderFlow(app) {
  app.classList.add("flow-app");
  for (const r of runs(EP.beats)) {
    const render = (bs) => {
      const box = el("div", "flow");
      box.append(...bs.map(beatNode));
      return [box];
    };
    app.append(sectionNode(r, render));
  }
}

function renderLog(app) {
  for (const s of EP.shots) {
    const row = el("div", "logrow unit");
    const meta = el("div", "meta");
    const a = el("a", "", mmss(s.start));
    a.href = `#s${s.id}`;
    row.id = `s${s.id}`;
    meta.append(a);
    const ids = EP.events.filter((e) => e.kind !== "song" && Math.min(e.end, s.end) - Math.max(e.start, s.start) > 0.05).map((e) => e.id);
    const t = { start: s.start, end: s.clip_end, poster: s.poster, clip: s.clip, sheet: s.sheet, frames: s.frames };
    row.append(meta, makeTile(t, "m"), textFor(ids));
    registerUnit(row);
    app.append(row);
  }
}

function renderPages(app) {
  const wrap = el("div", "pages");
  const rowsPerPage = 6;
  const cost = (b) => Math.min(3, 1 + (b.events.length > 3 ? 1 : 0) + (b.tiles.length > 4 ? 1 : 0));
  const build = (beats) => {
    const pages = [];
    let page = null, used = 0;
    const newPage = () => {
      page = el("div", "page");
      page.dir = opt.dir;
      page.style.setProperty("--rows", rowsPerPage);
      pages.push(page);
      used = 0;
    };
    for (const b of beats) {
      const c = cost(b);
      if (!page || used + c > rowsPerPage) newPage();
      const row = el("div", "prow unit");
      row.id = `b${b.id}`;
      row.style.gridRow = `span ${c}`;
      const tiles = el("div", "tiles");
      for (const t of b.tiles) tiles.append(makeTile(t, "m"));
      const cap = textFor(b.events);
      cap.classList.add("cap");
      row.append(tiles);
      if (b.events.length) row.append(cap);
      registerUnit(row);
      page.append(row);
      used += c;
    }
    pages.forEach((p, i) => p.append(el("span", "pageno", String(i + 1))));
    return pages;
  };
  for (const r of runs(EP.beats)) wrap.append(sectionNode(r, build));
  app.append(wrap);
}

// --------------------------------------------------------------- zoetrope
// The control: one <video> per segment, all on the same full.mp4 (the old mechanism).
const zcells = [];
function renderZoetrope(app) {
  const seg = EP.zoetrope_segment;
  const n = Math.floor(EP.duration / seg);
  const row = el("div", "zrow");
  for (let i = 0; i < n; i++) {
    const start = i * seg;
    const cell = el("div", "zcell unit");
    const v = document.createElement("video");
    v.muted = true;
    v.playsInline = true;
    v.preload = "none";
    v.dataset.start = start;
    v.style.aspectRatio = `${EP.video.w} / ${EP.video.h}`;
    v.addEventListener("click", () => openPlayer(start));
    const strip = el("div", "strip");
    for (const e of EP.events) if (e.kind !== "song" && e.start >= start && e.start < start + seg) strip.append(el("p", e.kind === "sign" ? "sign" : "", e.text));
    cell.append(v, strip);
    row.append(cell);
    zcells.push({ cell, v, start, playing: false });
    registerUnit(cell);
  }
  app.append(row);
  const loop = () => {
    for (const z of zcells) if (z.playing && z.v.currentTime >= z.start + seg) z.v.currentTime = z.start;
    requestAnimationFrame(loop);
  };
  requestAnimationFrame(loop);
}
function zoetropeRefresh() {
  if (opt.layout !== "zoetrope") return;
  const mid = innerHeight / 2;
  let want = new Set();
  const vis = zcells.filter((z) => visible.has(z.cell));
  if (opt.play === "all") want = new Set(vis);
  else if (opt.play === "focus") {
    const perRow = Math.max(1, Math.floor($("#app").clientWidth / 286));
    vis.sort((a, b) => Math.abs(a.cell.getBoundingClientRect().top - mid) - Math.abs(b.cell.getBoundingClientRect().top - mid));
    want = new Set(vis.slice(0, perRow));
  }
  for (const z of zcells) {
    if (want.has(z) && !z.playing) {
      if (!z.v.getAttribute("src")) z.v.src = EP.video.src;
      z.v.currentTime = z.start;
      z.v.play().catch(() => {});
      z.playing = true;
    } else if (!want.has(z) && z.playing) {
      z.v.pause();
      z.playing = false;
    }
  }
}

// --------------------------------------------------------------------- bar
function buildBar() {
  const bar = $("#bar");
  const group = (label, key, values) => {
    const g = el("span", "grp");
    g.append(el("b", "", label));
    for (const v of values) {
      const u = new URL(location.href);
      u.searchParams.set(key, v);
      const a = el("a", opt[key] === v ? "on" : "", v);
      a.href = u.search;
      g.append(a);
    }
    bar.append(g);
  };
  group("layout", "layout", ["flow", "beats", "pages", "log", "zoetrope"]);
  group("play", "play", ["focus", "all", "off"]);
  group("motion", "motion", ["flip", "video"]);
  if (opt.layout === "pages") group("dir", "dir", ["ltr", "rtl"]);
  const t = el("span", "grp", EP.title);
  t.style.color = "#9a9ba6";
  bar.append(t);
}

async function main() {
  EP = await (await fetch("episode.json")).json();
  document.title = EP.title;
  buildBar();
  const app = $("#app");
  if (P.get("tile")) app.style.setProperty("--flow-tile", `${parseInt(P.get("tile"))}px`);
  ({ flow: renderFlow, beats: renderBeats, pages: renderPages, log: renderLog, zoetrope: renderZoetrope }[opt.layout] || renderFlow)(app);
  window.__asc = { opt, stats, liveVideos, liveFlips, VIDEO_CAP, ready: true, EP };
  schedule();
}
main().catch((e) => {
  document.body.append(el("pre", "", "failed to load episode.json: " + e));
  console.error(e);
});
