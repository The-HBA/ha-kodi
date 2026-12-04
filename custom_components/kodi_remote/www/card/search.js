// Search and Library tabs of the remote card (prefix kc-search-).
// Search: one box (300 ms pause) over kodi_remote/search; Library: Continue watching, Next episodes and the pinned folders.
// Both open folders inside the card with kodi_remote/browse (paged, filtered, back arrow) and play with kodi_remote/play.
// One SearchTab per card and mode: no module state, so two cards never share anything but the browser's recent searches.
import { ic } from "../shared/icons.js";
import { esc, sourceName } from "../shared/format.js";
import { call } from "../shared/api.js";
import { iconName } from "./remote.js";

const PAUSE = 300;
const PAGE = 50;
const MAX_RECENT = 6;
const RECENT_KEY = "kodi.recent_searches";
const FILTERS = [
  ["all", "All", null],
  ["movie", "Movies", ["movie"]],
  ["tv", "TV shows", ["tvshow", "episode"]],
  ["music", "Music", ["artist", "album", "song"]],
];
const ORDER = ["movie", "tvshow", "episode", "musicvideo", "artist", "album", "song"];
const KIND = {
  movie: "Movie", tvshow: "TV show", season: "Season", episode: "Episode", musicvideo: "Music video", artist: "Artist", album: "Album",
  song: "Song", set: "Collection", genre: "Genre", video: "Video", audio: "Audio", picture: "Picture", folder: "Folder", addon: "Add-on",
};
const FIXED = [
  ["kodi://continue", "Continue watching", "play"],
  ["kodi://next_episodes", "Next episodes", "skipNext"],
];

export const SEARCH_CSS = `
.kc-search { min-height:0; }
.kc-search [hidden] { display:none; }
.kc-search-top, .kc-search-ftop { display:flex; flex-direction:column; gap:var(--kr-s2); flex:none; }
.kc-search-field .ks-ib { margin-inline-end:calc(-1 * var(--kr-s2)); }
.kc-search-field { border-radius:var(--kr-ir) var(--kr-ir) 0 0; }
.kc-search-scroll { flex:1; min-height:0; overflow-y:auto; overscroll-behavior:contain; touch-action:pan-y; display:flex; flex-direction:column; gap:var(--kr-s3); }
.kc-search-content { display:flex; flex-direction:column; gap:var(--kr-s3); }
.kc-search-bar { display:flex; align-items:center; gap:var(--kr-s2); }
.kc-search-bar b { flex:1; min-width:0; font-weight:var(--kr-w-medium); }
.kc-search-bar span { font-size:var(--kr-t-xs); color:var(--kr-text-2); }
.kc-search-row { flex-wrap:wrap; }
.kc-search-main { flex:1; min-width:0; display:flex; align-items:center; gap:var(--kr-s3); text-align:start; }
button.kc-search-main { min-height:52px; }
.kc-search-main .tx { flex:1; min-width:0; }
.kc-search-main .tx b, .kc-search-main .tx span { display:block; }
.kc-search-main .tx b { font-weight:var(--kr-w-regular, 400); }
.kc-search-main .tx b.ks-ell { white-space:normal; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow-wrap:anywhere; }
.kc-search-main .tx span { font-size:var(--kr-t-s); color:var(--kr-text-2); }
.kc-search-poster { width:40px; aspect-ratio:2/3; flex:none; border-radius:4px; background:var(--kr-ctl); display:grid; place-items:center; color:var(--kr-text-2); overflow:hidden; }
.kc-search-poster img { width:100%; height:100%; object-fit:cover; }
.kc-search-poster.sq { aspect-ratio:1; height:40px; }
.kc-search-acts { display:flex; align-items:center; gap:var(--kr-s1); flex:none; }
.kc-search-more { flex-basis:100%; display:flex; gap:var(--kr-s2); flex-wrap:wrap; padding:0 0 var(--kr-s2); padding-inline-start:52px; }
.kc-search-more .ks-btn { height:36px; padding:0 var(--kr-s3); font-size:var(--kr-t-s); }
.kc-search-chips { display:flex; flex-wrap:wrap; gap:var(--kr-s2); }
.kc-search-msg { min-height:0; }
.kc-search-msg:empty { display:none; }
.kc-search-tile { width:40px; height:40px; border-radius:4px; background:var(--kr-ctl); display:grid; place-items:center; flex:none; }
.kc-search-empty { padding:var(--kr-s4) var(--kr-s3); }
.kc-search-skel { display:flex; flex-direction:column; gap:var(--kr-s2); }
.kc-search-loadmore { align-self:center; }
.kc-search-ftop .ks-field { height:40px; }
`;

/** Recent searches live in this browser only; storage that is blocked or full just means none. */
function readRecent() {
  try {
    const list = JSON.parse(localStorage.getItem(RECENT_KEY) || "[]");
    return Array.isArray(list) ? list.filter((x) => typeof x === "string").slice(0, MAX_RECENT) : [];
  } catch {
    return [];
  }
}
function writeRecent(list) {
  try {
    localStorage.setItem(RECENT_KEY, JSON.stringify(list));
  } catch {
    /* storage unavailable */
  }
}

const safeUrl = (u) => (typeof u === "string" && /^(\/|data:image\/|https?:)/i.test(u) ? u : "");

/** The ref `kodi_remote/play` takes for an item (C2 MediaRef rules). */
const REF_KINDS = new Set(["movie", "tvshow", "season", "episode", "musicvideo", "artist", "album", "song", "set"]);
export function refOf(item) {
  if (item.id != null && REF_KINDS.has(item.kind)) return { kind: item.kind, id: item.id };
  if (item.playable && item.file) return { file: item.file };
  if (item.path) return { path: item.path };
  return null;
}

const isPlaying = (state, item) => {
  const p = state?.player;
  const cur = p?.item;
  if (!cur || !["playing", "paused", "buffering"].includes(p.state)) return false;
  if (item.id != null && cur.id != null) return item.kind === cur.kind && item.id === cur.id;
  return !!item.file && item.file === cur.file;
};

const errText = (err) => err?.message || (typeof err === "string" ? err : "That did not work");

// The root folder of an add-on is browsed once per page and box; only add-ons that offer a search entry are listed (L5).
const rootCache = new Map();
const WAIT_KEYBOARD = 5000;
const isSearchEntry = (x) =>
  !!x && typeof x.path === "string" && x.path.startsWith("plugin://") && (/[?&](action|mode)=search\b/i.test(x.path) || /^\s*search\b|\bsearch\s*$/i.test(x.title || ""));
function addonSearchPath(hass, target, addon) {
  const key = `${JSON.stringify(target)}|${addon.path}`;
  if (!rootCache.has(key)) {
    const job = call(hass, target, "browse", { path: addon.path, limit: 40 }).then(
      (answer) => (answer?.items || []).find(isSearchEntry)?.path || "",
      (err) => {
        rootCache.delete(key);
        throw err;
      },
    );
    rootCache.set(key, job);
  }
  return rootCache.get(key);
}

export class SearchTab {
  /** `view`: {hass, target, state, library, send, toast} from the card; `mode`: "search" or "library". */
  constructor(root, view, mode) {
    this._root = root;
    this._view = view;
    this._mode = mode;
    this._n = { s: 0, f: 0, a: 0 };
    const search = mode === "search";
    root.classList.add("kc-search", `kc-search-${mode}`);
    root.innerHTML = `${
      search
        ? `<div class="kc-search-top"><label class="ks-field kc-search-field">${ic("magnify", 20)}<input class="kc-search-input" type="text" enterkeyhint="search" autocomplete="off" autocapitalize="off" spellcheck="false" maxlength="100" dir="auto" placeholder="Search movies, shows, music" aria-label="Search the library"><button class="ks-ib kc-search-clear" data-act="clear" aria-label="Clear search" hidden>${ic("close", 20)}</button></label>
<div class="ks-seg kc-search-seg" style="--n:4" role="group" aria-label="Type">${FILTERS.map(([id, label]) => `<button data-type="${id}" aria-pressed="${id === "all"}">${label}</button>`).join("")}</div></div>`
        : ""
    }
<div class="kc-search-ftop" hidden><div class="kc-search-bar"><button class="ks-ib" data-act="back" aria-label="Back">${ic("arrowLeft", 24)}</button><b class="ks-ell kc-search-title" dir="auto"></b><span class="kc-search-count"></span><button class="ks-btn line kc-search-pin" data-act="pin" hidden></button></div>
<label class="ks-field kc-search-field">${ic("filterVariant", 20)}<input class="kc-search-filter" type="text" enterkeyhint="search" autocomplete="off" autocapitalize="off" spellcheck="false" dir="auto" placeholder="Filter this folder" aria-label="Filter this folder"></label></div>
<div class="ks-note kc-search-msg" role="status" aria-live="polite"></div>
<div class="kc-search-scroll"><div class="kc-search-content"></div></div>`;
    this._input = root.querySelector(".kc-search-input");
    this._filter = root.querySelector(".kc-search-filter");
    this._content = root.querySelector(".kc-search-content");
    this._scroll = root.querySelector(".kc-search-scroll");
    root.addEventListener("click", (event) => this._click(event));
    root.addEventListener("input", (event) => this._typed(event));
    root.addEventListener("keydown", (event) => this._key(event));
    this._init();
    this._paint();
  }

  _init() {
    this._q = "";
    this._type = "all";
    this._status = "idle";
    this._error = "";
    this._flat = [];
    this._total = 0;
    this._trail = [];
    this._folder = null;
    this._open = null;
    this._refocus = "";
    this._refocusTries = 0;
    this._addons = null;
    this._skipped = [];
    this._playingKey = "";
    this._recent = readRecent();
    if (this._input) this._input.value = "";
    if (this._filter) this._filter.value = "";
    this._root.querySelectorAll("[data-type]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.type === "all")));
    this._say("");
  }

  /** Drop everything and ignore answers still on their way (box changed, card removed). */
  reset() {
    clearTimeout(this._pause);
    clearTimeout(this._sayTimer);
    this._stopWaiting();
    this._n.s++;
    this._n.f++;
    this._n.a++;
    this._init();
    this._paint();
  }

  /** The tab became visible. */
  show() {
    if (this._mode === "search") {
      this._loadAddons();
      this._paint();
    }
  }

  /** The card's state or shortcuts changed: repaint only what depends on them. */
  refresh() {
    if (this._mode === "search") this._loadAddons();
    if (this._waiting && this._view.state?.keyboard) this._stopWaiting();
    const lib = this._mode === "library" && !this._folder ? JSON.stringify(this._view.library) : "";
    const key = `${this._playKey()}|${lib}|${this._pinKey()}`;
    if (key === this._playingKey) return;
    this._playingKey = key;
    this._paint();
  }

  _playKey() {
    const p = this._view.state?.player;
    return p?.item ? `${p.state}:${p.item.kind}:${p.item.id}:${p.item.file}` : "";
  }

  // ---------- input ----------

  _typed(event) {
    if (event.target === this._input) {
      this._q = this._input.value;
      this._root.querySelector(".kc-search-clear").hidden = !this._q;
      clearTimeout(this._pause);
      if (this._q.trim()) this._pause = setTimeout(() => this._runSearch(), PAUSE);
      else this._runSearch();
    } else if (event.target === this._filter) {
      clearTimeout(this._pause);
      this._pause = setTimeout(() => this._applyFilter(), PAUSE);
    }
  }

  _key(event) {
    if (event.key !== "Enter" || event.isComposing || event.keyCode === 229) return;
    if (event.target === this._input) {
      event.preventDefault();
      clearTimeout(this._pause);
      this._runSearch();
    } else if (event.target === this._filter) {
      event.preventDefault();
      clearTimeout(this._pause);
      this._applyFilter();
    }
  }

  _click(event) {
    const el = event.target.closest("[data-act], [data-type], [data-chip], [data-addon]");
    if (!el || !this._root.contains(el)) return;
    this._refocus = "";
    this._refocusTries = 0;
    if (el.dataset.type) {
      this._type = el.dataset.type;
      this._root.querySelectorAll("[data-type]").forEach((b) => b.setAttribute("aria-pressed", String(b === el)));
      clearTimeout(this._pause);
      if (this._q.trim()) this._runSearch();
      return;
    }
    if (el.dataset.chip !== undefined) {
      this._input.value = this._q = this._recent[Number(el.dataset.chip)] || "";
      this._root.querySelector(".kc-search-clear").hidden = !this._q;
      return this._runSearch();
    }
    if (el.dataset.addon !== undefined) return this._openAddonSearch(this._addons?.[Number(el.dataset.addon)]);
    const rows = this._rows();
    const item = rows[Number(el.dataset.i)];
    switch (el.dataset.act) {
      case "clear":
        this._input.value = this._q = "";
        el.hidden = true;
        this._runSearch();
        this._input.focus();
        break;
      case "back":
        this._back();
        break;
      case "pin":
        this._togglePin();
        break;
      case "forget":
        this._recent = [];
        writeRecent([]);
        this._paint();
        break;
      case "retry":
        if (this._folder) this._load(0);
        else this._runSearch();
        break;
      case "more":
        if (this._folder) this._load(this._folder.fetched || this._folder.items.length);
        break;
      case "menu":
        this._open = this._open === el.dataset.i ? null : el.dataset.i;
        this._paint();
        break;
      case "open":
        if (item?.path) this._openFolder(item.path, item.title);
        break;
      case "short":
        this._openFolder(el.dataset.path, el.dataset.title);
        break;
      case "play":
        if (item) this._play(item, "now", item.resume ? true : undefined);
        break;
      case "restart":
        if (item) this._play(item, "now", false);
        break;
      case "next":
      case "queue":
        if (item) this._play(item, el.dataset.act, undefined, el.dataset.i);
        break;
      default:
    }
  }

  // ---------- search ----------

  _runSearch() {
    const q = this._q.trim();
    const n = ++this._n.s;
    this._open = null;
    if (!q || !this._view.target || !this._view.hass) {
      this._status = "idle";
      this._flat = [];
      return this._paint();
    }
    this._status = "loading";
    this._paint();
    const kinds = FILTERS.find((f) => f[0] === this._type)[2];
    call(this._view.hass, this._view.target, "search", { query: q, ...(kinds ? { kinds } : {}), limit: 20 }).then(
      (answer) => {
        if (n !== this._n.s) return;
        const results = answer?.results || {};
        this._flat = ORDER.flatMap((kind) => (Array.isArray(results[kind]) ? results[kind] : [])).filter((x) => x && x.kind !== "action");
        const totals = Object.values(answer?.totals || {}).reduce((a, b) => a + (Number(b) || 0), 0);
        this._total = Math.max(totals, this._flat.length);
        this._status = "done";
        if (this._flat.length) this._remember(q);
        this._paint();
      },
      (err) => {
        if (n !== this._n.s) return;
        this._status = "error";
        this._error = errText(err);
        this._paint();
      },
    );
  }

  _remember(q) {
    this._recent = [q, ...readRecent().filter((r) => r.toLowerCase() !== q.toLowerCase())].slice(0, MAX_RECENT);
    writeRecent(this._recent);
  }

  // Add-ons that can be searched on the TV: the enabled video add-ons whose root folder has a search entry.
  _loadAddons() {
    if (this._addons || !this._view.target || !this._view.hass) return;
    const n = ++this._n.a;
    const { hass, target } = this._view;
    this._addons = [];
    this._skipped = [];
    call(hass, target, "browse", { path: "kodi://addons/video", limit: 50 })
      .then((answer) => {
        const all = (answer?.items || []).filter((x) => x.path && String(x.path).startsWith("plugin://"));
        return Promise.all(all.map((a) => addonSearchPath(hass, target, a).then((searchPath) => ({ ...a, searchPath }), () => ({ ...a, failed: true, searchPath: "" }))));
      })
      .then(
        (found) => {
          if (n !== this._n.a) return;
          this._addons = found.filter((a) => a.searchPath);
          this._skipped = found.filter((a) => !a.searchPath && !a.failed).map((a) => a.title);
          this._paint();
        },
        () => {
          if (n === this._n.a) this._addons = [];
        },
      );
  }

  // Kodi shows the add-on's own search; its keyboard prompt then appears in the card (KodiState.keyboard).
  // The card waits up to 5 s for it, else says so.
  _openAddonSearch(addon) {
    if (!addon?.searchPath) return;
    this._stopWaiting();
    this._view.send("activate_window", { window: "videos", parameters: [addon.searchPath] });
    this._waiting = setTimeout(() => {
      this._waiting = null;
      if (!this._view.state?.keyboard) this._view.toast?.({ message: `${addon.title} did not ask for text` });
    }, WAIT_KEYBOARD);
  }

  _stopWaiting() {
    clearTimeout(this._waiting);
    this._waiting = null;
  }

  // ---------- pins ----------

  _pinKey() {
    const pins = this._view.pins;
    return pins && this._folder ? String(pins.has(this._folder.path)) : "";
  }

  async _togglePin() {
    const pins = this._view.pins;
    const folder = this._folder;
    if (!pins || !folder) return;
    const button = this._root.querySelector(".kc-search-pin");
    button.disabled = true;
    try {
      if (pins.has(folder.path)) await pins.remove(folder.path);
      else await pins.add({ path: folder.path, title: folder.title || "Folder" });
    } catch (err) {
      this._view.toast?.(err);
    }
    button.disabled = false;
    this._paint();
  }

  // ---------- folders ----------

  _openFolder(path, title) {
    if (!path) return;
    this._trail.push({ path, title: title || "" });
    this._enter();
  }

  _enter() {
    const top = this._trail[this._trail.length - 1];
    this._folder = { path: top.path, title: top.title, items: [], total: 0, filter: "", status: "loading" };
    this._filter.value = "";
    this._open = null;
    this._say("");
    this._load(0);
  }

  _back() {
    this._trail.pop();
    this._n.f++;
    this._open = null;
    if (this._trail.length) this._enter();
    else {
      this._folder = null;
      this._paint();
    }
  }

  _applyFilter() {
    const text = this._filter.value.trim();
    if (!this._folder || text === this._folder.filter) return;
    this._folder.filter = text;
    this._load(0);
  }

  _load(start) {
    const folder = this._folder;
    if (!folder || !this._view.target || !this._view.hass) return;
    const n = ++this._n.f;
    folder.status = start ? "more" : "loading";
    if (!start) folder.items = [];
    this._paint();
    const extra = { path: folder.path, start, limit: PAGE, ...(folder.filter ? { filter: { text: folder.filter } } : {}) };
    call(this._view.hass, this._view.target, "browse", extra).then(
      (answer) => {
        if (n !== this._n.f || folder !== this._folder) return;
        const raw = Array.isArray(answer?.items) ? answer.items : [];
        const items = raw.filter((x) => x && x.kind !== "action");
        folder.items = start ? folder.items.concat(items) : items;
        folder.fetched = start + raw.length;
        folder.total = Number(answer?.total) || folder.fetched;
        if (answer?.title) folder.title = answer.title;
        folder.status = "done";
        this._paint();
      },
      (err) => {
        if (n !== this._n.f || folder !== this._folder) return;
        folder.status = "error";
        folder.error = errText(err);
        this._paint();
      },
    );
  }

  // ---------- play ----------

  async _play(item, mode, resume, at) {
    const ref = refOf(item);
    if (!ref || !this._view.target) return;
    try {
      await call(this._view.hass, this._view.target, "play", { item: ref, mode, ...(resume === undefined ? {} : { resume }) });
    } catch (err) {
      this._view.toast?.(err);
      return;
    }
    if (mode === "next") this._say(`Plays next: ${item.title}`);
    else if (mode === "queue") this._say(`Added to the queue: ${item.title}`);
    if (mode !== "now") {
      this._open = null;
      this._refocus = JSON.stringify(["menu", String(at), null, null, null]); // the menu closes: focus goes back to its button
      this._paint();
    }
  }

  _say(text) {
    clearTimeout(this._sayTimer);
    const el = this._root.querySelector(".kc-search-msg");
    el.textContent = text;
    if (text) this._sayTimer = setTimeout(() => (el.textContent = ""), 4000);
  }

  // ---------- paint ----------

  _rows() {
    return this._folder ? this._folder.items : this._mode === "search" ? this._flat : [];
  }

  _paint() {
    const folder = this._folder;
    const top = this._root.querySelector(".kc-search-top");
    if (top) top.hidden = !!folder;
    this._root.querySelector(".kc-search-ftop").hidden = !folder;
    if (folder) {
      this._root.querySelector(".kc-search-title").textContent = folder.title || "Folder";
      this._root.querySelector(".kc-search-count").textContent = folder.status === "loading" ? "" : String(folder.total);
      this._paintPin(folder);
    }
    const html = folder ? this._folderHtml(folder) : this._mode === "search" ? this._searchHtml() : this._libraryHtml();
    const at = this._scroll.scrollTop;
    if (html !== this._html) {
      // Repainting replaces the buttons: remember which one had focus and focus its twin.
      const active = this._root.getRootNode().activeElement;
      if (!this._refocus && active && this._content.contains(active)) this._refocus = focusKey(active);
      this._html = html;
      this._content.innerHTML = html;
      this._scroll.scrollTop = at;
      if (this._refocus) {
        const twin = [...this._content.querySelectorAll("button")].find((b) => !b.disabled && focusKey(b) === this._refocus);
        if (twin) {
          twin.focus({ preventScroll: true });
          this._refocus = "";
        } else if (this._refocusTries++ > 0) this._refocus = "";
        else this._refocusTries = 1;
      }
    }
  }

  // The Pin button of the folder bar: only where the card offers pins (the Kodi card), not for Kodi's own virtual folders.
  _paintPin(folder) {
    const button = this._root.querySelector(".kc-search-pin");
    const pins = this._view.pins;
    button.hidden = !pins || String(folder.path).startsWith("kodi://");
    if (button.hidden) return;
    const pinned = pins.has(folder.path);
    button.classList.toggle("tone", pinned);
    button.classList.toggle("line", !pinned);
    button.setAttribute("aria-pressed", String(pinned));
    button.innerHTML = `${ic(pinned ? "pin" : "pinOutline", 18)}${pinned ? "Pinned" : "Pin"}`;
    button.setAttribute("aria-label", pinned ? `Unpin ${folder.title || "folder"}` : `Pin ${folder.title || "folder"}`);
  }

  _rowHtml(item, i) {
    const state = this._view.state;
    const playing = isPlaying(state, item);
    const browsable = !!item.browsable && !!item.path;
    const canPlay = !!refOf(item) && (!!item.playable || (browsable && item.id != null));
    const url = safeUrl(item.art?.poster) || safeUrl(item.art?.thumb);
    const square = ["album", "song", "artist", "folder", "addon", "genre"].includes(item.kind);
    const poster = `<span class="kc-search-poster${square ? " sq" : ""}">${url ? `<img src="${esc(url)}" alt="" loading="lazy">` : ic(iconFor(item), 20)}</span>`;
    const info = [KIND[item.kind] || "", ["episode", "song", "album", "season", "musicvideo"].includes(item.kind) ? item.subtitle : item.year || item.subtitle]
      .concat(item.source && !["library", "files"].includes(item.source) ? [sourceName(item.source)] : [])
      .filter(Boolean)
      .join(" · ");
    const main = `<${browsable ? `button data-act="open" data-i="${i}" aria-label="Open ${esc(item.title)}"` : "div"} class="kc-search-main">${poster}<span class="tx"><b class="ks-ell" dir="auto">${esc(item.title)}</b><span class="ks-ell" dir="auto">${esc(info)}</span></span></${browsable ? "button" : "div"}>`;
    let acts = "";
    if (playing) acts += `<span class="ks-badge">Playing</span>`;
    else if (canPlay && !browsable) acts += `<button class="ks-btn tone" data-act="play" data-i="${i}" aria-label="${item.resume ? "Resume" : "Play"} ${esc(item.title)}">${ic("play", 18)}${item.resume ? "Resume" : "Play"}</button>`;
    if (browsable) acts += `<span class="ks-sec" aria-hidden="true">${ic("chevronRight", 20)}</span>`;
    if (canPlay) {
      acts += `<button class="ks-ib" data-act="menu" data-i="${i}" aria-expanded="${this._open === String(i)}" aria-label="More for ${esc(item.title)}">${ic("dotsVertical", 20)}</button>`;
    }
    let more = "";
    if (this._open === String(i)) {
      more = `<div class="kc-search-more">${browsable || playing ? `<button class="ks-btn line" data-act="play" data-i="${i}">${ic("play", 18)}Play</button>` : ""}${item.resume && !browsable ? `<button class="ks-btn line" data-act="restart" data-i="${i}">${ic("replay", 18)}Start over</button>` : ""}<button class="ks-btn line" data-act="next" data-i="${i}">${ic("playlistPlay", 18)}Play next</button><button class="ks-btn line" data-act="queue" data-i="${i}">${ic("playlistPlus", 18)}Add to queue</button></div>`;
    }
    return `<div class="ks-li kc-search-row" data-row="${i}">${main}<span class="kc-search-acts">${acts}</span>${more}</div>`;
  }

  _listHtml(items, offset = 0) {
    return `<div class="ks-list">${items.map((item, i) => this._rowHtml(item, i + offset)).join("")}</div>`;
  }

  _skeleton() {
    return `<div class="kc-search-skel" aria-busy="true"><div class="ks-skel"></div><div class="ks-skel"></div><div class="ks-skel"></div></div>`;
  }

  _errorHtml(text) {
    return `<div class="ks-grp"><div class="ks-note error">${ic("alertCircleOutline", 16)}<span dir="auto">${esc(text)}</span></div><button class="ks-btn line" data-act="retry">${ic("replay", 18)}Try again</button></div>`;
  }

  _addonsHtml() {
    const addons = this._addons || [];
    const skipped = this._skipped || [];
    if (!addons.length && !skipped.length) return "";
    const many = skipped.length > 1;
    const note = skipped.length
      ? `<div class="ks-note kc-search-addon-note">${esc(skipped.join(", "))} ${many ? "have" : "has"} no search of its own: search ${many ? "them" : "it"} in the library above.</div>`
      : "";
    const rows = addons
      .map(
        (a, i) =>
          `<button class="ks-li kc-search-row kc-search-main" data-addon="${i}" aria-label="Search inside ${esc(a.title)}"><span class="kc-search-tile">${ic("puzzle", 20)}</span><span class="tx"><b class="ks-ell" dir="auto">${esc(a.title)}</b><span>Opens its search on the TV; you type here when Kodi asks</span></span><span class="ks-sec" aria-hidden="true">${ic("chevronRight", 20)}</span></button>`,
      )
      .join("");
    return `<div class="ks-grp kc-search-addons"><div class="ks-gh"><b>Search inside an add-on</b></div>${rows ? `<div class="ks-list">${rows}</div>` : ""}${note}</div>`;
  }

  _recentHtml() {
    if (!this._recent.length) return "";
    return `<div class="ks-grp kc-search-recent"><div class="ks-gh"><b>Recent searches</b><button class="link" data-act="forget">Clear</button></div><div class="kc-search-chips">${this._recent
      .map((r, i) => `<button class="ks-chip" data-chip="${i}" dir="auto">${ic("history", 16)}${esc(r)}</button>`)
      .join("")}</div></div>`;
  }

  _searchHtml() {
    const q = this._q.trim();
    if (this._status === "loading") return this._skeleton();
    if (this._status === "error") return this._errorHtml(this._error);
    if (this._status === "done" && q) {
      if (!this._flat.length) {
        return `<div class="ks-empty kc-search-empty"><span>Nothing matches “${esc(q)}”.</span></div>${this._addonsHtml()}${this._recentHtml()}`;
      }
      const shown = this._flat.length;
      return `<div class="ks-grp kc-search-results"><div class="ks-gh"><b>Library</b><span>${this._total > shown ? `${shown} of ${this._total}` : `${shown} ${shown === 1 ? "result" : "results"}`}</span></div>${this._listHtml(this._flat)}</div>${this._addonsHtml()}${this._recentHtml()}`;
    }
    return `${this._addonsHtml()}${this._recentHtml()}`;
  }

  _libraryHtml() {
    const fixed = FIXED.map(
      ([path, title, icon]) =>
        `<button class="ks-li kc-search-main kc-search-row" data-act="short" data-path="${esc(path)}" data-title="${esc(title)}"><span class="kc-search-tile">${ic(icon, 20)}</span><span class="tx"><b class="ks-ell">${esc(title)}</b></span><span class="ks-sec" aria-hidden="true">${ic("chevronRight", 20)}</span></button>`,
    ).join("");
    const fixedPaths = new Set(FIXED.map((f) => f[0]));
    const pinned = (this._view.library || []).filter((s) => s?.path && !fixedPaths.has(s.path));
    const list = pinned
      .map(
        (s) =>
          `<button class="ks-li kc-search-main kc-search-row" data-act="short" data-path="${esc(s.path)}" data-title="${esc(s.title)}"><span class="kc-search-tile">${ic(iconName(s.icon), 20)}</span><span class="tx"><b class="ks-ell" dir="auto">${esc(s.title)}</b></span><span class="ks-sec" aria-hidden="true">${ic("chevronRight", 20)}</span></button>`,
      )
      .join("");
    return `<div class="ks-grp kc-search-fixed"><div class="ks-gh"><b>Watch</b></div><div class="ks-list">${fixed}</div></div>${
      list ? `<div class="ks-grp kc-search-pinned"><div class="ks-gh"><b>Libraries and pinned folders</b><span>${pinned.length}</span></div><div class="ks-list">${list}</div></div>` : ""
    }`;
  }

  _folderHtml(folder) {
    if (folder.status === "loading") return this._skeleton();
    if (folder.status === "error") return this._errorHtml(folder.error);
    if (!folder.items.length) {
      return `<div class="ks-empty kc-search-empty"><span>${folder.filter ? `Nothing matches “${esc(folder.filter)}”.` : "This folder is empty."}</span></div>`;
    }
    const more =
      (folder.fetched || 0) < folder.total
        ? `<button class="ks-btn line kc-search-loadmore" data-act="more"${folder.status === "more" ? " disabled" : ""}>Load more · ${folder.fetched} of ${folder.total}</button>`
        : "";
    return `${this._listHtml(folder.items)}${more}`;
  }
}

const focusKey = (el) => JSON.stringify(["act", "i", "chip", "addon", "path"].map((k) => el.dataset[k] ?? null));

function iconFor(item) {
  if (item.kind === "song" || item.kind === "album" || item.kind === "artist") return "musicNote";
  if (item.kind === "addon") return "puzzle";
  if (item.path && !item.playable) return "folder";
  return "movie";
}
