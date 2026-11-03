"use strict";
// Anime skim comic viewer. No build step. URL params:
//   layout=flow|beats|log|zoetrope  tile=<px>  play=focus|all|hover|off  motion=video|flip  sound=on  q=<search>
// Jumps write #e<event id> so a position can be linked; #b<beat>, #s<shot>, #z<cell> also work.
const P = new URLSearchParams(location.search);
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
const opt = {
  layout: P.get("layout") || "flow",
  play: P.get("play") || (reducedMotion ? "hover" : "focus"),
  motion: P.get("motion") || "video",
  sound: P.get("sound") === "on",
};
const VIDEO_CAP = 8; // hard cap on live motion <video> elements
const TICK_MS = 500; // refresh + watchdog cadence, independent of scroll/intersection events
const STALL_MS = 1500; // an attached video that has not started by now gets kicked again
const MAX_TRIES = 6;
const $ = (sel, root = document) => root.querySelector(sel);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
};
const mmss = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
const now = () => performance.now();

let EP = null;
const unitEls = new Set(); // elements that group tiles (beat / log row / zoetrope cell)
const visible = new Set(); // units currently intersecting the viewport
const stats = {
  videoAttach: 0, flipAttach: 0, started: 0, retry: 0, giveUp: 0,
  playRejected: 0, playAborted: 0, videoError: 0, lastReject: "", latency: [],
};
const ptr = { x: -1, y: -1, tile: null }; // pointer position and the tile under it

// ------------------------------------------------------------------ player
const playerBox = $("#player");
const playerVideo = $("#player-video");
function openPlayer(t) {
  playerBox.hidden = false;
  setHoverSound(null);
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
// -------------------------------------------------------------- hover sound
// With sound on, the hovered tile's audio plays from the full episode file on one shared <audio>,
// kept in step with the tile's silent loop: it follows the clip's position, so each time the clip
// wraps the audio wraps with it. An <audio> on the mp4 decodes only the audio track.
const hoverAudio = new Audio();
hoverAudio.preload = "none";
const snd = { fig: null, timer: 0 }; // an interval, not rAF: rAF stalls in hidden or occluded windows
function tileClock(fig) {
  // episode time the hovered tile is showing right now
  const t = fig._tile, m = fig._m;
  if (m && m.tagName === "VIDEO" && m.readyState >= 2) return t.zoe ? m.currentTime : t.start + m.currentTime;
  return null;
}
function soundStep() {
  const fig = snd.fig;
  if (!fig) return;
  const t = fig._tile;
  const want = tileClock(fig);
  if (want !== null) {
    if (Math.abs(hoverAudio.currentTime - want) > 0.2) hoverAudio.currentTime = want;
  } else if (hoverAudio.currentTime >= t.end || hoverAudio.currentTime < t.start - 0.5) {
    hoverAudio.currentTime = t.start; // flip motion, or video not ready: loop the audio on its own
  }
}
function setHoverSound(fig) {
  if (!opt.sound || !playerBox.hidden) fig = null;
  if (fig === snd.fig) return;
  snd.fig = fig;
  if (!fig) {
    hoverAudio.pause();
    clearInterval(snd.timer);
    snd.timer = 0;
    return;
  }
  if (!hoverAudio.getAttribute("src")) hoverAudio.src = EP.video.src;
  hoverAudio.currentTime = tileClock(fig) ?? fig._tile.start;
  const p = hoverAudio.play();
  if (p && p.catch)
    p.catch((e) => {
      if (e.name === "NotAllowedError") setBlocked(true);
    });
  if (!snd.timer) snd.timer = setInterval(soundStep, 50);
}
function toggleSound() {
  opt.sound = !opt.sound;
  const b = $("#sound");
  b.classList.toggle("on", opt.sound);
  b.setAttribute("aria-pressed", String(opt.sound));
  // in-place, without a reload: the click is the user gesture that lets audio play
  const u = new URL(location.href);
  if (opt.sound) u.searchParams.set("sound", "on");
  else u.searchParams.delete("sound");
  history.replaceState(null, "", u);
  updateBarLinks();
  setHoverSound(opt.sound ? ptr.tile : null);
}

function closePlayer() {
  playerVideo.pause();
  playerVideo.removeAttribute("src");
  playerVideo.load();
  playerBox.hidden = true;
}
$("#player-close").addEventListener("click", closePlayer);

// ------------------------------------------------------------------- tiles
function makeTile(t, cls, onClick) {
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
  fig.addEventListener("click", onClick || (() => openPlayer(t.start)));
  return fig;
}

// ------------------------------------------------------------ motion: video
// A tile's <video> sits above its poster and stays transparent until it is actually playing,
// so a tile is never black. play() failures are counted, not swallowed, and retried.
let blocked = false;
function setBlocked(b) {
  if (blocked === b) return;
  blocked = b;
  $("#notice").hidden = !b;
}
function kick(v) {
  const p = v.play();
  if (p && p.catch)
    p.catch((e) => {
      if (e.name === "AbortError") return void stats.playAborted++; // src swapped or removed
      stats.playRejected++;
      stats.lastReject = `${e.name}: ${e.message}`;
      if (e.name === "NotAllowedError") {
        v._st.blocked = true;
        setBlocked(true);
      }
    });
}
function startZoe(fig, v) {
  // the control mechanism: a window onto the shared proxy; seek only once metadata is there
  v.addEventListener("loadedmetadata", () => {
    v.currentTime = fig._tile.start;
    kick(v);
  }, { once: true });
}
function attachVideo(fig) {
  const t = fig._tile;
  const v = document.createElement("video");
  v.muted = true;
  v.defaultMuted = true;
  v.loop = !t.zoe;
  v.playsInline = true;
  v.preload = t.zoe ? "metadata" : "auto";
  v.disablePictureInPicture = true;
  const st = { t0: now(), tries: 0, lastT: -1, progress: now(), ok: false, blocked: false };
  v._st = st;
  v.addEventListener("playing", () => {
    st.blocked = false;
    setBlocked(false);
    if (st.ok) return;
    st.ok = true;
    stats.started++;
    stats.latency.push(Math.round(now() - st.t0));
    fig.classList.add("live");
  });
  v.addEventListener("error", () => {
    stats.videoError++;
    stats.lastReject = `media error ${v.error ? v.error.code : "?"}`;
  });
  if (t.zoe) startZoe(fig, v);
  v.src = t.clip;
  fig.append(v);
  fig._m = v;
  stats.videoAttach++;
  kick(v);
}
// Restart an attached video that errored, never started, or stopped advancing.
function watchdog(fig) {
  const v = fig._m;
  const st = v._st;
  const t = now();
  if (v.currentTime !== st.lastT) {
    st.lastT = v.currentTime;
    st.progress = t;
  }
  if (st.ok && !v.paused && !v.error && t - st.progress < 2500) return;
  if (st.blocked || (t - st.t0 < STALL_MS && !v.error)) return;
  if (st.tries >= MAX_TRIES) {
    if (!st.gaveUp) { st.gaveUp = true; stats.giveUp++; }
    return;
  }
  st.tries++;
  stats.retry++;
  if (v.error || v.networkState === HTMLMediaElement.NETWORK_NO_SOURCE || !st.ok) {
    v.removeAttribute("src");
    v.load();
    if (fig._tile.zoe) startZoe(fig, v);
    v.src = fig._tile.clip;
  }
  st.progress = t;
  kick(v);
}

// ------------------------------------------------------------- motion: flip
function attachFlip(fig) {
  const t = fig._tile;
  if (!t.sheet || t.frames < 2) return;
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

function attachMotion(fig) {
  if (fig._m) return;
  if (opt.motion === "video") attachVideo(fig);
  else attachFlip(fig);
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
  fig.classList.remove("live");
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

// IntersectionObserver is the fast path; a periodic scan reconciles anything it missed.
let lastScan = 0;
function scanVisible() {
  const t = now();
  if (t - lastScan < 1000) return;
  lastScan = t;
  for (const u of unitEls) {
    const r = u.getBoundingClientRect();
    if (r.bottom > 0 && r.top < innerHeight) visible.add(u);
    else visible.delete(u);
  }
}

const centre = (f) => {
  const r = f.getBoundingClientRect();
  return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
};

// Units on the same visual row (flow wraps beats into rows of differing heights) form one row;
// the row whose extent contains, or is nearest, the viewport centre line is the focus row.
function focusRow() {
  const mid = innerHeight / 2;
  const items = [];
  for (const u of visible) {
    const r = u.getBoundingClientRect();
    items.push({ u, top: r.top, bottom: r.bottom });
  }
  items.sort((a, b) => a.top - b.top);
  const rows = [];
  for (const it of items) {
    const last = rows[rows.length - 1];
    if (last && Math.abs(it.top - last.top) <= 3) {
      last.units.push(it.u);
      last.bottom = Math.max(last.bottom, it.bottom);
    } else rows.push({ top: it.top, bottom: it.bottom, units: [it.u] });
  }
  let best = null, bd = Infinity;
  for (const r of rows) {
    const d = r.top <= mid && r.bottom >= mid ? 0 : Math.min(Math.abs(r.top - mid), Math.abs(r.bottom - mid));
    if (d < bd) { bd = d; best = r; }
  }
  return best ? best.units : [];
}

let focused = [];
function hoverTarget() {
  if (ptr.x < 0) return null;
  const f = document.elementFromPoint(ptr.x, ptr.y)?.closest(".tile");
  return f && f._tile ? f : null;
}
function refresh() {
  scanVisible();
  const hov = opt.play === "off" ? null : (ptr.tile = hoverTarget());
  let base = [];
  if (opt.play === "focus") {
    const row = focusRow();
    for (const u of row) base.push(...u.querySelectorAll(".tile"));
    for (const u of focused) if (!row.includes(u)) u.classList.remove("in-focus");
    for (const u of row) u.classList.add("in-focus");
    focused = row;
  } else {
    for (const u of focused) u.classList.remove("in-focus");
    focused = [];
    if (opt.play === "all") for (const u of visible) base.push(...u.querySelectorAll(".tile"));
  }
  // order: hovered first, then by distance from the hovered tile (else from the screen centre),
  // so when the cap bites, the live video furthest from the pointer is the one evicted
  const ref = hov ? centre(hov) : { x: innerWidth / 2, y: innerHeight / 2 };
  const dist = (f) => {
    const c = centre(f);
    return Math.hypot(c.x - ref.x, (c.y - ref.y) * 0.5);
  };
  base = base.filter((f) => f !== hov).map((f) => [dist(f), f]).sort((a, b) => a[0] - b[0]).map((x) => x[1]);
  let desired = hov ? [hov, ...base] : base;
  if (opt.motion === "video") desired = desired.slice(0, VIDEO_CAP);
  const want = new Set(desired);
  for (const f of document.querySelectorAll(".tile")) if (f._m && !want.has(f)) detachMotion(f);
  for (const f of desired) attachMotion(f);
  if (opt.motion === "video") for (const f of desired) if (f._m) watchdog(f);
  setHoverSound(hov);
}
setInterval(refresh, TICK_MS);

// Pointer: the tile under it always wins, and starts synchronously rather than waiting for a frame.
addEventListener("pointermove", (e) => {
  ptr.x = e.clientX;
  ptr.y = e.clientY;
  if (opt.play === "off") return;
  const f = e.target.closest ? e.target.closest(".tile") : null;
  if (f !== ptr.tile) refresh();
}, { passive: true });
document.addEventListener("mouseout", (e) => {
  if (e.relatedTarget) return;
  ptr.x = ptr.y = -1;
  refresh();
});
// Browsers may refuse autoplay until the page has had a user gesture; retry on the first one.
const retryAll = () => {
  for (const v of document.querySelectorAll(".tile video")) {
    v._st.blocked = false;
    v._st.tries = 0;
    kick(v);
  }
  if (snd.fig && hoverAudio.paused) hoverAudio.play().catch(() => {});
};
addEventListener("pointerdown", retryAll);
addEventListener("keydown", retryAll);

// -------------------------------------------------------------- text blocks
function eventNode(e) {
  const p = el("p", e.kind === "dialogue" ? "line" : e.kind);
  if (e.kind === "dialogue") {
    p.append(el("time", "", mmss(e.start)), document.createTextNode(e.text));
    p.addEventListener("click", () => openPlayer(e.start));
  } else p.textContent = e.text;
  p.dataset.t = e.start;
  p.dataset.eid = e.id;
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
function openWrap(wrap) {
  if (!wrap.hidden) return;
  wrap.hidden = false;
  if (wrap._btn) wrap._btn.textContent = "hide";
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
  wrap._btn = btn;
  for (const n of render(run.beats)) wrap.append(n);
  btn.addEventListener("click", () => {
    if (wrap.hidden) openWrap(wrap);
    else { wrap.setAttribute("hidden", "until-found"); btn.textContent = "show"; }
    schedule();
  });
  wrap.addEventListener("beforematch", () => { btn.textContent = "hide"; schedule(); });
  frag.append(bar, wrap);
  return frag;
}

function renderBeats(app) {
  for (const r of runs(EP.beats)) app.append(sectionNode(r, (bs) => bs.map(beatNode)));
}

// Beats wrapped left to right so a conversation reads as a strip.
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

// The control: one cell per segment, each a window onto the same full.mp4 (the old mechanism),
// now under the same live-video cap and showing the covering tile's poster instead of black.
function renderZoetrope(app) {
  const seg = EP.zoetrope_segment;
  const n = Math.ceil(EP.duration / seg);
  const row = el("div", "zrow");
  for (let i = 0; i < n; i++) {
    const start = i * seg;
    const end = Math.min(EP.duration, start + seg);
    const cell = el("div", "zcell unit");
    cell.id = `z${i}`;
    const poster = tileAt(Math.min(EP.duration - 0.01, start + 1)).poster;
    cell.append(makeTile({ start, end, poster, clip: EP.video.src, zoe: true }, "z", () => openPlayer(start)));
    const strip = el("div", "strip");
    for (const e of EP.events) {
      if (e.kind === "song" || e.start < start || e.start >= end) continue;
      const p = el("p", e.kind === "sign" ? "sign" : "", e.text);
      p.dataset.eid = e.id;
      strip.append(p);
    }
    cell.append(strip);
    row.append(cell);
    registerUnit(cell);
  }
  app.append(row);
  // a zoetrope window loops its own segment of the shared file
  const loop = () => {
    for (const v of document.querySelectorAll(".tile video")) {
      const t = v.closest(".tile")._tile;
      if (t.zoe && v._st.ok && v.currentTime >= t.end) v.currentTime = t.start;
    }
    requestAnimationFrame(loop);
  };
  requestAnimationFrame(loop);
}

// --------------------------------------------------------------- time lookup
function bsearch(arr, t, key = "start") {
  let lo = 0, hi = arr.length - 1;
  while (lo < hi) {
    const m = (lo + hi + 1) >> 1;
    if (arr[m][key] <= t) lo = m; else hi = m - 1;
  }
  return arr[lo];
}
// The tile (poster and clip) that covers time t: the one holding the shot that contains t.
function tileAt(t) {
  const shot = bsearch(EP.shots, t);
  const beat = EP.beats[shot.beat];
  return beat.tiles.find((x) => x.shots.includes(shot.id)) || bsearch(beat.tiles, t);
}
const beatOfEvent = new Map();

// ------------------------------------------------------------------ search
// Folding is 1:1 with UTF-16 units so match offsets map straight back onto the original text.
const fold = (s) => {
  let out = "";
  for (let i = 0; i < s.length; i++) {
    const b = s[i].normalize("NFD").replace(/\p{M}/gu, "");
    const c = (b[0] || " ").toLowerCase();
    out += /[\p{L}\p{N}]/u.test(c) ? c : " ";
  }
  return out;
};
const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
// every term must match; a "double quoted" run matches as a phrase
function parseQuery(q) {
  const terms = [];
  for (const m of q.matchAll(/"([^"]*)"|(\S+)/g)) {
    const words = fold(m[1] ?? m[2]).split(/\s+/).filter(Boolean);
    if (words.length) terms.push(new RegExp(words.map(esc).join("\\s+"), "g"));
  }
  return terms;
}

let searchIdx = [];
const S = { hits: [], sel: -1, q: "", terms: [], open: false, prev: new Map(), next: new Map() };
function buildSearchIndex() {
  searchIdx = EP.events.map((e) => ({ e, f: fold(e.text) }));
  for (const list of [EP.events.filter((e) => e.kind !== "song"), EP.events.filter((e) => e.kind === "song")])
    list.forEach((e, i) => { S.prev.set(e.id, list[i - 1]); S.next.set(e.id, list[i + 1]); });
}
function runSearch(q) {
  S.q = q;
  S.terms = parseQuery(q);
  S.sel = -1;
  S.hits = S.terms.length
    ? searchIdx.filter(({ f }) => S.terms.every((r) => { r.lastIndex = 0; return r.test(f); })).map((x) => x.e)
    : [];
  renderResults();
  updateUrl();
}
function highlight(box, text) {
  const f = fold(text);
  const spans = [];
  for (const r of S.terms) {
    r.lastIndex = 0;
    for (const m of f.matchAll(r)) spans.push([m.index, m.index + m[0].length]);
  }
  spans.sort((a, b) => a[0] - b[0]);
  const merged = [];
  for (const s of spans) {
    const last = merged[merged.length - 1];
    if (last && s[0] <= last[1]) last[1] = Math.max(last[1], s[1]);
    else merged.push([...s]);
  }
  let pos = 0;
  for (const [a, b] of merged) {
    box.append(document.createTextNode(text.slice(pos, a)), el("mark", "", text.slice(a, b)));
    pos = b;
  }
  box.append(document.createTextNode(text.slice(pos)));
}
const RESULT_LIMIT = 400;
function renderResults() {
  const list = $("#hits");
  list.textContent = "";
  const count = $("#hitcount");
  if (!S.terms.length) {
    count.textContent = "";
    setPanel(false);
    return;
  }
  setPanel(true);
  count.textContent = `${S.hits.length} ${S.hits.length === 1 ? "match" : "matches"}` + (S.hits.length > RESULT_LIMIT ? ` (first ${RESULT_LIMIT} shown)` : "");
  $("#results-head").textContent = count.textContent;
  if (!S.hits.length) list.append(el("p", "nohits", "nothing found"));
  S.hits.slice(0, RESULT_LIMIT).forEach((e, i) => {
    const row = el("div", "hit");
    row.dataset.i = i;
    row.setAttribute("role", "option");
    const tile = makeTile(tileAt(e.start), "hit-tile", () => {});
    tile.querySelector(".ts").remove();
    const body = el("div", "hit-body");
    const head = el("div", "hit-head");
    head.append(el("time", "", mmss(e.start)));
    if (e.kind !== "dialogue") head.append(el("span", `kind ${e.kind}`, e.kind));
    body.append(head);
    const ctx = (c) => c && body.append(el("div", "ctx", c.text));
    ctx(S.prev.get(e.id));
    const m = el("div", "match");
    highlight(m, e.text);
    body.append(m);
    ctx(S.next.get(e.id));
    row.append(tile, body);
    row.addEventListener("click", () => selectHit(i));
    list.append(row);
  });
  $("#results").scrollTop = 0;
}
function selectHit(i, jump = true) {
  const n = Math.min(S.hits.length, RESULT_LIMIT);
  if (!n) return;
  S.sel = Math.max(0, Math.min(n - 1, i));
  for (const r of $("#hits").children) r.classList.toggle("sel", +r.dataset.i === S.sel);
  $("#hits").children[S.sel]?.scrollIntoView({ block: "nearest" });
  if (jump) jumpToEvent(S.hits[S.sel]);
}

// Keep the main view anchored on what is on screen while the panel changes its width.
let lastFocusEl = null;
function setPanel(open) {
  if (S.open === open) return;
  const anchor = [...visible].sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top).find((u) => u.getBoundingClientRect().bottom > 0);
  const before = anchor ? anchor.getBoundingClientRect().top : 0;
  S.open = open;
  $("#results").hidden = !open;
  document.body.classList.toggle("has-results", open);
  if (anchor) scrollBy(0, anchor.getBoundingClientRect().top - before);
  schedule();
}
function closeSearch() {
  setPanel(false);
  const q = $("#q");
  if (lastFocusEl && lastFocusEl.isConnected && lastFocusEl !== q) lastFocusEl.focus();
  else (document.activeElement || q).blur();
}

// ----------------------------------------------------------------- jumping
function targetFor(e) {
  if (opt.layout === "log") return $(`#s${bsearch(EP.shots, e.start).id}`);
  if (opt.layout === "zoetrope") return $(`#z${Math.floor(e.start / EP.zoetrope_segment)}`);
  return $(`#b${beatOfEvent.get(e.id)}`);
}
function jumpToEvent(e, { hash = true } = {}) {
  const box = targetFor(e);
  if (!box) return;
  const wrap = box.closest(".songwrap");
  if (wrap) openWrap(wrap); // collapsed OP/ED sections open first
  box.scrollIntoView({ block: "center" });
  const flash = $(`[data-eid="${e.id}"]`, box) || box;
  flash.classList.remove("flash");
  void flash.offsetWidth;
  flash.classList.add("flash");
  if (hash) history.replaceState(null, "", urlWith(`#e${e.id}`));
  updateBarLinks();
  schedule();
}
function urlWith(hash) {
  const u = new URL(location.href);
  if (S.q) u.searchParams.set("q", S.q); else u.searchParams.delete("q");
  u.hash = hash ?? location.hash;
  return u;
}
function updateBarLinks() {
  for (const a of $("#bar").querySelectorAll("a[data-key]")) {
    const u = new URL(location.href);
    u.searchParams.set(a.dataset.key, a.dataset.value);
    u.hash = location.hash.startsWith("#e") ? location.hash : "";
    a.href = u.search + u.hash;
  }
}
function updateUrl() {
  history.replaceState(null, "", urlWith());
  updateBarLinks();
}
// #e<event> #b<beat> #s<shot> #z<cell> on load
function jumpFromHash() {
  const m = /^#([ebsz])(\d+)$/.exec(location.hash);
  if (!m) return;
  if (m[1] === "e") {
    if (EP.events[+m[2]]) jumpToEvent(EP.events[+m[2]], { hash: false });
    return;
  }
  const t = $(location.hash);
  if (!t) return;
  const wrap = t.closest(".songwrap");
  if (wrap) openWrap(wrap);
  t.scrollIntoView({ block: "center" });
}

// --------------------------------------------------------------------- bar
function buildBar() {
  const bar = $("#bar");
  const group = (label, key, values) => {
    const g = el("span", "grp");
    g.append(el("b", "", label));
    for (const v of values) {
      const a = el("a", opt[key] === v ? "on" : "", v);
      a.dataset.key = key;
      a.dataset.value = v;
      g.append(a);
    }
    bar.append(g);
  };
  group("layout", "layout", ["flow", "beats", "log", "zoetrope"]);
  group("play", "play", ["focus", "all", "hover", "off"]);
  group("motion", "motion", ["video", "flip"]);
  const sg = el("span", "grp");
  const sb = el("button", opt.sound ? "on" : "", "hover sound");
  sb.id = "sound";
  sb.type = "button";
  sb.title = "play the hovered clip's audio, looped with it (m)";
  sb.setAttribute("aria-pressed", String(opt.sound));
  sb.addEventListener("click", toggleSound);
  sg.append(sb);
  bar.append(sg);
  const form = el("form", "grp search");
  form.setAttribute("role", "search");
  const q = el("input");
  q.id = "q";
  q.type = "search";
  q.placeholder = "search dialogue, signs, songs  ( / )";
  q.autocomplete = "off";
  q.spellcheck = false;
  q.setAttribute("aria-label", "search the episode");
  const count = el("span", "count");
  count.id = "hitcount";
  form.append(q, count);
  form.addEventListener("submit", (e) => e.preventDefault());
  bar.append(form, el("span", "grp title", EP.title));
  new ResizeObserver(() => document.documentElement.style.setProperty("--bar-h", `${bar.offsetHeight}px`)).observe(bar);

  q.addEventListener("input", () => runSearch(q.value));
  q.addEventListener("focus", () => {
    if (S.terms.length) setPanel(true);
  });
  addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return; // never touch Ctrl+F and friends
    const typing = e.target instanceof HTMLElement && (e.target.matches("input, textarea, select") || e.target.isContentEditable);
    if (e.key === "m" && !typing) toggleSound();
    else if (e.key === "/" && !typing) {
      e.preventDefault();
      lastFocusEl = document.activeElement;
      q.focus();
      q.select();
    } else if (e.key === "Escape") {
      if (!playerBox.hidden) closePlayer();
      else if (S.open) { e.preventDefault(); closeSearch(); }
      else if (e.target === q) q.blur();
    } else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && S.open && (e.target === q || $("#results").contains(e.target))) {
      e.preventDefault();
      selectHit(S.sel < 0 ? 0 : S.sel + (e.key === "ArrowDown" ? 1 : -1));
    } else if (e.key === "Enter" && S.open && e.target === q) {
      e.preventDefault();
      selectHit(S.sel < 0 ? 0 : S.sel);
    }
  });
  $("#results").addEventListener("click", () => $("#results").focus({ preventScroll: true }));
}

async function main() {
  EP = await (await fetch("episode.json")).json();
  document.title = EP.title;
  EP.beats.forEach((b) => b.events.forEach((id) => beatOfEvent.set(id, b.id)));
  buildBar();
  buildSearchIndex();
  const app = $("#app");
  if (P.get("tile")) app.style.setProperty("--flow-tile", `${parseInt(P.get("tile"))}px`);
  ({ flow: renderFlow, beats: renderBeats, log: renderLog, zoetrope: renderZoetrope }[opt.layout] || renderFlow)(app);
  window.__asc = {
    opt, stats, liveVideos, liveFlips, VIDEO_CAP, ready: true, EP, S, refresh, jumpToEvent, runSearch,
    hovered: () => ptr.tile,
    sound: () => ({ tile: snd.fig?._tile?.start ?? null, t: hoverAudio.currentTime, paused: hoverAudio.paused, clock: snd.fig ? tileClock(snd.fig) : null }),
  };
  updateBarLinks();
  if (P.get("q")) {
    $("#q").value = P.get("q");
    runSearch(P.get("q"));
  }
  jumpFromHash();
  schedule();
}
main().catch((e) => {
  document.body.append(el("pre", "", "failed to load episode.json: " + e));
  console.error(e);
});
