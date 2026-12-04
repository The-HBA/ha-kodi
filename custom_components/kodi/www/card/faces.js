// The pieces of the Kodi card that its two layouts share (DESIGN.md, "Kodi card"): the YAML options with their
// defaults, the strip, the pinned-folder tiles, the D-pad, the keys, the dock and the idle "what to watch" view.
// Class prefix kk-. Every function returns an HTML string; the card decides where it goes.
import { ic } from "../shared/icons.js";
import { esc } from "../shared/format.js";
import { iconName } from "./remote.js";

export const SCREENS = ["now", "remote", "library", "search"];
export const DEFAULT_BUTTONS = ["keyboard", "back", "home", "info", "menu"];

/** Every button the owner can put in the dock: icon, label, and what it does (`key` = a control key, `btn` = the card does it). */
export const BUTTONS = {
  back: { icon: "arrowULeftTop", label: "Back", key: "back" },
  home: { icon: "home", label: "Home", key: "home" },
  info: { icon: "informationOutline", label: "Info", key: "info" },
  menu: { icon: "menu", label: "Menu", key: "context_menu" },
  keyboard: { icon: "keyboard", label: "Keyboard", btn: "keyboard" },
  subtitles: { icon: "subtitles", label: "Subtitles", btn: "subtitles", needs: "video" },
  audio: { icon: "audioVideo", label: "Audio", btn: "audio", needs: "video" },
  player: { icon: "tune", label: "Player", key: "osd" },
  stop: { icon: "stop", label: "Stop", btn: "stop", needs: "player" },
  queue: { icon: "playlistPlay", label: "Queue", btn: "queue" },
  fullscreen: { icon: "fullscreen", label: "Full screen", key: "fullscreen" },
  power: { icon: "power", label: "Power", btn: "power" },
};

const list = (value, allowed, fallback) => {
  const seen = new Set();
  const out = (Array.isArray(value) ? value : []).filter((x) => allowed.includes(x) && !seen.has(x) && seen.add(x));
  return out.length ? out : fallback;
};

/** The YAML options with their defaults; wrong values fall back to the default, never throw. */
export function normalizeConfig(config = {}) {
  const show = config.show && typeof config.show === "object" ? config.show : {};
  return {
    ...config,
    layout: config.layout === "tabs" ? "tabs" : "faces",
    show: { poster: show.poster !== false, times: show.times !== false, volume: show.volume !== false, clock: show.clock !== false },
    buttons: list(config.buttons, Object.keys(BUTTONS), DEFAULT_BUTTONS),
    auto_switch: config.auto_switch !== false,
    idle_now: config.idle_now === "hide" ? "hide" : "show",
    when_off: config.when_off === "collapse" ? "collapse" : "dim",
    tabs: list(config.tabs, SCREENS, SCREENS),
  };
}

const safeUrl = (u) => (typeof u === "string" && /^(\/|data:image\/|https?:)/i.test(u) ? u : "");
const artOf = (item, ...kinds) => safeUrl(kinds.map((k) => item?.art?.[k]).find(Boolean));

/** "1 h 21 min left" from a resume point, or "". */
export function leftText(item) {
  const r = item?.resume;
  if (!r || !r.total) return "";
  const min = Math.max(1, Math.round((r.total - r.position) / 60));
  return min >= 60 ? `${Math.floor(min / 60)} h ${min % 60} min left` : `${min} min left`;
}

const pct = (item) => {
  const r = item?.resume;
  return r?.total ? Math.min(100, Math.max(0, (r.position / r.total) * 100)) : 0;
};

/** "S2 E3 · Title" for an episode, else the year or nothing. */
const secondLine = (item) => {
  if (item.kind === "episode" && item.season != null && item.episode != null) return `S${item.season} E${item.episode} · ${item.title}`;
  return item.subtitle || "";
};

// ---------- strip (Two faces, narrow) ----------

/** The 56 px strip at the top of the Remote face: what plays (tap: the Now face) or what to resume. */
export function renderStrip(player, resume) {
  const item = player?.item && player.state !== "idle" ? player.item : null;
  if (item) {
    const art = artOf(item, "poster", "thumb");
    const playing = player.state === "playing" || player.state === "buffering";
    return `<div class="kk-strip"><button class="kk-strip-main" data-btn="now" aria-label="Show what plays">
      ${art ? `<img src="${esc(art)}" alt="">` : `<span class="kk-strip-noart">${ic("television", 20)}</span>`}
      <span class="kk-strip-t"><b class="ks-ell" dir="auto">${esc(item.title)}</b><span class="ks-prog kk-strip-prog"><span class="trk"><i></i></span></span></span>
      ${ic("chevronRight", 24)}</button>
      <button class="ks-ib" data-btn="playpause" aria-label="${playing ? "Pause" : "Play"}">${ic(playing ? "pause" : "play", 24)}</button></div>`;
  }
  if (resume) {
    const art = artOf(resume, "thumb", "fanart", "poster");
    const left = leftText(resume);
    return `<div class="kk-strip">${art ? `<img src="${esc(art)}" alt="">` : `<span class="kk-strip-noart">${ic("television", 20)}</span>`}
      <span class="kk-strip-t"><b class="ks-ell" dir="auto">Resume ${esc(resume.show || resume.title)}</b><span class="ks-xs ks-sec ks-ell">${esc([left, "Continue watching"].filter(Boolean).join(" · "))}</span></span>
      <button class="kk-resume" data-btn="resume" aria-label="Resume ${esc(resume.title)}">${ic("play", 24)}</button></div>`;
  }
  return `<div class="kk-strip"><span class="kk-strip-noart">${ic("television", 20)}</span>
    <span class="kk-strip-t"><b class="ks-ell">Nothing is playing</b><span class="ks-xs ks-sec ks-ell">Choose something in Library or Search</span></span></div>`;
}

// ---------- pinned folders ----------

/** Pinned folders, 3 per row. `tile`: add the dashed Pin tile (it takes the 6th place; tabs show six pins instead). */
export function renderPins(shortcuts, tile) {
  const max = tile ? 5 : 6;
  const buttons = (shortcuts || [])
    .slice(0, max)
    .map((s, i) => `<button data-short="${i}">${ic(iconName(s.icon), 20)}<span class="ks-ell" dir="auto">${esc(s.title)}</span></button>`);
  if (tile) buttons.push(`<button class="kk-pin" data-btn="pin">${ic("plus", 20)}<span>Pin</span></button>`);
  if (!buttons.length) return "";
  return `<div class="kk-pins"><div class="ks-gh"><b>Open on the TV</b><span>pinned folders</span></div><div class="ks-short">${buttons.join("")}</div></div>`;
}

// ---------- D-pad, keys, dock ----------

const arrow = (cls, key, icon, label) => `<button class="${cls}" data-key="${key}" aria-label="${label}">${ic(icon, 32)}</button>`;

export function renderPad() {
  return `<div class="ks-pad kk-pad">${arrow("up", "up", "chevronUp", "Up")}${arrow("left", "left", "chevronLeft", "Left")}<button class="ok" data-key="select" aria-label="Select">OK</button>${arrow("right", "right", "chevronRight", "Right")}${arrow("down", "down", "chevronDown", "Down")}</div>`;
}

/** One button of the dock or a key row. `has`: {video, player}; a button that needs one it lacks is disabled. */
function button(id, has, cls) {
  const b = BUTTONS[id];
  const off = (b.needs === "video" && !has.video) || (b.needs === "player" && !has.player);
  const what = b.key ? `data-key="${b.key}"` : `data-btn="${b.btn}"`;
  return `<button class="${cls}" ${what}${off ? " disabled" : ""}>${ic(b.icon, 20)}<span class="ks-ell">${esc(b.label)}</span></button>`;
}

/** The three keys under the D-pad (Two faces and wide). */
export const renderKeys3 = (has) => `<div class="ks-keys kk-keys3">${["player", "subtitles", "stop"].map((id) => button(id, has, "")).join("")}</div>`;

/** The owner's buttons as a 3-per-row grid (Tabs layout, narrow). */
export const renderKeysList = (ids, has) => `<div class="ks-keys kk-keys-list">${ids.map((id) => button(id, has, "")).join("")}</div>`;

/** The dock: the owner's buttons, 5 per row. */
export const renderDock = (ids, has) => ids.map((id) => button(id, has, "kk-dock-btn")).join("");

// ---------- idle: what to watch ----------

const tile = (item, i) => {
  const art = artOf(item, "fanart", "thumb", "poster");
  return `<button class="ks-tile" data-play="c${item.id}"><span class="pic">${art ? `<img class="land" src="${esc(art)}" alt="" loading="lazy">` : `<img class="land" alt="">`}<span class="bar"><i style="width:${pct(item)}%"></i></span></span>
    <b class="ks-ell" dir="auto">${esc(item.show || item.title)}</b><span class="ks-xs ks-sec ks-ell">${esc(leftText(item) || secondLine(item))}</span></button>`;
};

const episode = (item, i) => {
  const art = artOf(item, "thumb", "fanart", "poster");
  return `<button class="ks-li tap kk-ep" data-play="n${item.id}"><span class="kk-ep-pic">${art ? `<img src="${esc(art)}" alt="" loading="lazy">` : ""}</span>
    <span class="tx"><span class="ks-ell" dir="auto" style="display:block">${esc(item.show || item.title)}</span><span class="ks-xs ks-sec ks-ell" dir="auto" style="display:block">${esc(secondLine(item))}</span></span>${ic("play", 24)}</button>`;
};

/** Nothing plays: Continue watching, a Resume button, Next episodes. `idle` = {cont, next, loaded}. */
export function renderIdle(idle) {
  const { cont = [], next = [], loaded = false } = idle || {};
  if (!loaded) return `<div class="ks-skel"></div><div class="ks-skel"></div><div class="ks-skel"></div>`;
  if (!cont.length && !next.length) {
    return `<div class="ks-empty">${ic("television", 32)}<span>Nothing to continue yet</span><button class="ks-btn tone" data-btn="library">${ic("viewGrid", 18)}Open Library</button></div>`;
  }
  const first = cont[0];
  return `${
    cont.length
      ? `<div class="ks-gh"><b>Nothing is playing</b><span>Continue watching</span></div>
    <div class="ks-row kk-cont">${cont.map(tile).join("")}</div>
    <button class="ks-btn fill kk-resume-btn" data-btn="resume">${ic("play", 18)}Resume ${esc(first.show || first.title)}</button>`
      : `<div class="ks-gh"><b>Nothing is playing</b></div>`
  }
    ${next.length ? `<div class="ks-gh"><b>Next episodes</b><span>${next.length}</span></div><div class="ks-list">${next.map(episode).join("")}</div>` : ""}`;
}

export const CSS = `
:host { display:block; }
.kk-card { box-sizing:border-box; --kr-pad:196px; --kr-pad-ok:84px; height:var(--kodi-card-height, 664px); gap:var(--kr-s3); }
.kk-card.is-wide { height:var(--kodi-card-height, 600px); }
.kk-card [hidden] { display:none; }
.kk-head .name { min-width:0; }
.kk-head .name b, .kk-head .name span { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; display:block; }
.kk-head .ks-ib, .kk-head .ks-power { flex:none; }
.kk-head { gap:var(--kr-s2); }
.kk-head .icon, .kk-back { flex:none; margin-inline-end:var(--kr-s1); }
.kk-back { width:40px; height:40px; border-radius:50%; display:grid; place-items:center; background:var(--kr-sel); color:var(--kr-accent); position:relative; }
.kk-back::after { content:""; position:absolute; inset:-2px; }
.kk-status:empty { display:none; }
.kk-card button { touch-action:manipulation; user-select:none; -webkit-user-select:none; }
.kk-card.is-off .kk-body, .kk-card.is-off .kk-dock { opacity:.35; pointer-events:none; }
.kk-card.is-off.collapse-off .kk-body, .kk-card.is-off.collapse-off .kk-dock, .kk-card.is-off.collapse-off .kk-status, .kk-card.is-off.collapse-off .kk-tabs { display:none; }

.kk-body { flex:1; min-height:0; display:flex; flex-direction:column; }
.kk-left, .kk-rem { display:contents; }
.kk-pane { display:none; flex:1; min-height:0; flex-direction:column; gap:var(--kr-s3); overflow-y:auto; overscroll-behavior:contain; scrollbar-width:thin; }
.kk-card[data-main="now"] .kk-p-now, .kk-card[data-main="remote"] .kk-p-remote, .kk-card[data-main="tracks"] .kk-p-tracks,
.kk-card[data-main="library"] .kk-p-library, .kk-card[data-main="search"] .kk-p-search { display:flex; }
.kk-p-library, .kk-p-search { overflow:hidden; }
.kk-card.is-wide .kk-body { display:grid; grid-template-columns:minmax(0, 1fr) minmax(0, 1fr); column-gap:var(--kr-s4); }
.kk-card.is-wide .kk-left, .kk-card.is-wide .kk-rem { display:flex; flex-direction:column; min-width:0; min-height:0; }
.kk-card.is-wide .kk-rem { border-inline-start:1px solid var(--kr-line); padding-inline-start:var(--kr-s4); }
.kk-card.is-wide .kk-p-remote { display:flex; }
.kk-card.is-wide .kk-p-now .kc-now-vol { display:none; }

.kk-strip { display:flex; align-items:center; gap:var(--kr-s3); flex:none; height:56px; padding:0 6px; border:1px solid var(--kr-line); border-radius:var(--kr-r); }
.kk-strip img, .kk-strip-noart { width:44px; height:40px; border-radius:6px; object-fit:cover; background:var(--kr-ctl); flex:none; display:grid; place-items:center; color:var(--kr-text-2); }
.kk-strip-main { flex:1; min-width:0; display:flex; align-items:center; gap:var(--kr-s3); height:100%; text-align:start; }
.kk-strip-t { flex:1; min-width:0; display:flex; flex-direction:column; gap:2px; }
.kk-strip-t b { font-weight:var(--kr-w-medium); }
.kk-strip-prog .trk { display:block; height:4px; margin:4px 0 0; border-radius:2px; background:var(--kr-ctl); position:relative; }
.kk-strip-prog .trk i { position:absolute; inset:0 auto 0 0; border-radius:2px; background:var(--kr-accent); }
.kk-resume { width:44px; height:44px; flex:none; border-radius:50%; background:var(--kr-accent); color:var(--kr-on-accent); display:grid; place-items:center; }
.kk-pins { display:flex; flex-direction:column; gap:var(--kr-s2); flex:none; }
.kk-pins .ks-gh b { font-size:var(--kr-t-m); }
.kk-pins .ks-short button { min-width:0; }
.kk-pins .ks-short .ks-ell { flex:1; text-align:start; }
.kk-pin { border:1px dashed var(--kr-line); background:none !important; color:var(--kr-accent); justify-content:center; }
.kk-pin svg { color:var(--kr-accent) !important; }
.kk-pad { flex:none; }
.kk-keys3, .kk-keys-list { flex:none; }
.kk-keys-list { row-gap:var(--kr-s2); }
.kk-keys3 button, .kk-keys-list button { min-width:0; }
.kk-vol { flex:none; }
.kk-card .ks-vol .sl { height:6px; margin:17px 0; border-radius:3px; overflow:visible; }
.kk-card .ks-vol .sl::before { content:""; position:absolute; inset:-17px 0; }
.kk-card .ks-vol .sl i { border-radius:3px; }
.kk-card .ks-vol .sl i::after { content:""; position:absolute; right:-8px; top:50%; width:16px; height:16px; margin-top:-8px; border-radius:50%; background:var(--kr-accent); }
.kk-card .ks-vol .sl i::after { right:auto; inset-inline-end:-8px; }
[dir="rtl"] .kk-back svg, [dir="rtl"] .kk-strip-main > svg { transform:scaleX(-1); }
.kk-card .ks-vol.is-muted .sl i::after { opacity:.6; }
.kk-pane .ks-vol .sl, .kk-pane .ks-prog .trk { touch-action:none; }
.kk-pane .ks-prog .trk { cursor:pointer; }
.kk-pane .ks-ib { flex:none; }
.kk-pane .ks-grp .ks-gh .link { min-height:24px; }
.kk-pane .ks-seg button small { max-width:100%; overflow:hidden; text-overflow:ellipsis; }
.kk-pane .ks-li { width:100%; text-align:start; }
.kk-pane .ks-ib:disabled { opacity:.38; }
.kk-pane .ks-now { flex:none; }
.kk-p-now { gap:var(--kr-s2); }
.kk-p-now .kc-now-vol { order:9; }
.kk-card.is-wide .kk-p-now .ks-now img { width:64px; }
.kk-pane .ks-grp, .kk-pane .ks-row, .kk-pane .ks-list, .kk-pane .ks-gh, .kk-pane .ks-prog, .kk-pane .ks-tr, .kk-pane .ks-vol, .kk-pane .ks-btn { flex:none; }
.kc-now-noart { display:block; }
.kk-row, .kk-cont { --w:min(300px, 78%); }
.kk-cont .ks-tile { text-align:start; }
.kk-ep-pic { width:64px; height:40px; border-radius:6px; overflow:hidden; background:var(--kr-ctl); flex:none; }
.kk-ep-pic img { width:100%; height:100%; object-fit:cover; display:block; }
.kk-resume-btn { align-self:flex-start; }
.kk-dock { display:grid; grid-template-columns:repeat(5, minmax(0, 1fr)); gap:var(--kr-s2); flex:none; }
.kk-dock-btn { height:56px; min-width:0; padding:0; border-radius:var(--kr-ir); background:var(--kr-ctl); display:flex; flex-direction:column; align-items:center; justify-content:center; gap:2px; font-size:var(--kr-t-xs); }
.kk-dock-btn .ks-ell { max-width:100%; }
.kk-dock-btn:active, .kk-keys3 button:active { background-image:linear-gradient(var(--kr-press), var(--kr-press)); }
@media (hover:hover) { .kk-dock-btn:hover { background-image:linear-gradient(var(--kr-hover), var(--kr-hover)); } }
.kk-card [disabled] { opacity:.38; }
.kk-card[data-poster="0"] .ks-now img, .kk-card[data-poster="0"] .kk-strip img { display:none; }
.kk-card[data-times="0"] .ks-prog .tm { display:none; }
.kk-card[data-volume="0"] .kc-now-vol, .kk-card[data-volume="0"] .kk-vol { display:none; }
.kk-kb { display:contents; }
.kk-kb > .kc-kbd { flex:none; }
.kk-kb .kc-keyboard-row { display:flex; gap:var(--kr-s2); justify-content:flex-end; }
.kk-kb .ks-field input { text-align:start; }
.kk-card .ks-field input:focus-visible { outline:none; }
.kk-tracks { display:flex; flex-direction:column; gap:var(--kr-s3); }
dialog.ks-sheet.bottom { color:var(--kr-text); }
`;
