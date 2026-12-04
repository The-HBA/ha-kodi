// <kodi-card>: the one Kodi card, remote and media together (DESIGN.md "Kodi card", DECISIONS #20).
// Plain ES module, no build step. Prefix kk- (docs/contracts.md, C4); the panes live in card/.
// Layout `faces` (Remote face, Now face, dock) or `tabs`; a card 600 px or wider shows now and remote side by side.
import "./kodi-card-editor.js";
import { ic } from "./shared/icons.js";
import { esc, sourceName } from "./shared/format.js";
import { adoptStyles } from "./shared/styles.js";
import { call, control, targetOf } from "./shared/api.js";
import { KodiFeed } from "./shared/state.js";
import { bindNow, renderNow, tickNow } from "./card/now.js";
import { bindRemote, paintVolume, renderVolume } from "./card/remote.js";
import { closeSearch, handleStreams, renderAudioGroup, renderSubsGroup, renderTracks } from "./card/streams.js";
import { SearchTab, SEARCH_CSS, refOf } from "./card/search.js";
import { KEYBOARD_CSS, KeyboardSheet } from "./card/keyboard.js";
import { CSS, normalizeConfig, renderDock, renderIdle, renderKeys3, renderKeysList, renderPad, renderPins, renderStrip } from "./card/faces.js";

const WIDE = 600;
const TAB_LABELS = { now: "Now", remote: "Remote", library: "Library", search: "Search" };
const LEFT = ["library", "search", "tracks"];

const MAX_PINS = 30;

// A new shortcut for a folder: an id of 1 to 64 characters [a-z0-9_-] that no other shortcut uses.
function newShortcut(list, { path, title }) {
  if (list.length >= MAX_PINS) throw { code: "invalid_format", message: `${MAX_PINS} pinned folders is the most` };
  const base = String(title || "folder").toLowerCase().replace(/[^a-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 48) || "folder";
  let id = base;
  for (let n = 2; list.some((x) => x.id === id); n++) id = `${base}-${n}`;
  return { id, title: String(title || "Folder").slice(0, 80), path, icon: "mdi:folder" };
}

const hasItem = (state) => !!state?.available && !!state.player?.item && !["idle", "off"].includes(state.player.state);

class KodiCard extends HTMLElement {
  static getConfigElement() {
    return document.createElement("kodi-card-editor");
  }

  static getStubConfig(hass) {
    const ids = Object.keys(hass?.states || {}).filter((id) => id.startsWith("media_player."));
    const own = ids.find((id) => hass.entities?.[id]?.platform === "kodi");
    return { type: "custom:kodi-card", entity: own || ids[0] || "" };
  }

  constructor() {
    super();
    this._state = null;
    this._feed = null;
    this._feedKey = "";
    this._failed = false;
    this._shortcuts = [];
    this._homeShortcuts = [];
    this._idle = { cont: [], next: [], loaded: false };
    this._screen = null;
    this._wide = false;
    this._typing = false;
    this.attachShadow({ mode: "open" });
  }

  setConfig(config) {
    if (!config?.entity) throw new Error("Choose a Kodi media player entity");
    this._config = normalizeConfig(config);
    this._screen = null;
    this._prevPlaying = undefined;
    if (this._state) this._onState();
    this._build();
    this._connect();
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._connect();
    if (this._el) this._renderHead();
  }

  getCardSize() {
    return 13;
  }

  connectedCallback() {
    this._timer = setInterval(() => this._tick(), 500);
    this._observe();
    this._connect();
  }

  disconnectedCallback() {
    clearInterval(this._timer);
    clearTimeout(this._idleTimer);
    this._resize?.disconnect();
    this._resize = null;
    this._stopFeed();
    this._stopRepeat?.();
    for (const tab of Object.values(this._tabs || {})) tab.reset();
    this._shown = {};
    closeSearch(this._view);
  }

  _stopFeed() {
    this._feed?.stop();
    this._feed = null;
    this._feedKey = "";
  }

  // The object the pane modules work with; getters keep it current.
  get _view() {
    if (!this._viewObj) {
      const card = this;
      this._viewObj = {
        get hass() { return card._hass; },
        get state() { return card._state; },
        get target() { return card._target; },
        get root() { return card._el; },
        get shortcuts() { return card._shortcuts; },
        get library() { return card._homeShortcuts; },
        pins: {
          has: (path) => card._homeShortcuts.some((x) => x.path === path),
          add: (folder) => card._editShortcuts((list) => (list.some((x) => x.path === folder.path) ? list : [...list, newShortcut(list, folder)])),
          remove: (path) => card._editShortcuts((list) => list.filter((x) => x.path !== path)),
        },
        get elapsed() { return card._feed?.elapsed ?? 0; },
        get tz() { return card._hass?.config?.time_zone; },
        toast: (err) => card._toast(err),
        send: (action, value) => card._send(action, value),
        request: (action, value) => (card._target && card._hass ? control(card._hass, card._target, action, value) : Promise.reject(new Error("Kodi is not reachable"))),
        tab: (name) => card._go(name),
      };
    }
    return this._viewObj;
  }

  _send(action, value) {
    if (!this._target || !this._hass) return Promise.resolve();
    return control(this._hass, this._target, action, value).catch((err) => this._toast(err));
  }

  // Errors of actions are Home Assistant's own toast.
  _toast(err) {
    const message = err?.message || (typeof err === "string" ? err : "That did not work");
    this.dispatchEvent(new CustomEvent("hass-notification", { detail: { message }, bubbles: true, composed: true }));
  }

  _observe() {
    if (this._resize || !this._el || typeof ResizeObserver === "undefined") return;
    this._resize = new ResizeObserver(([entry]) => {
      const wide = entry.contentRect.width >= WIDE;
      if (wide !== this._wide) {
        this._wide = wide;
        this._render();
      }
    });
    this._resize.observe(this._el);
  }

  _connect() {
    if (!this._hass || !this._config || !this.isConnected) return;
    const target = targetOf(this._hass, this._config.entity);
    const key = JSON.stringify([this._config.entity, target]);
    if (key === this._feedKey) return;
    this._feed?.stop();
    this._feed = null;
    this._feedKey = key;
    this._target = target;
    this._state = null;
    this._failed = false;
    this._shortcuts = [];
    this._homeShortcuts = [];
    this._idle = { cont: [], next: [], loaded: false };
    this._idleFor = "";
    this._prevPlaying = undefined;
    this._screen = null;
    this._typing = false;
    this._stopRepeat?.();
    for (const tab of Object.values(this._tabs || {})) tab.reset();
    this._shown = {};
    if (!target) {
      this._render();
      return;
    }
    this._feed = new KodiFeed(this._hass, target, (state, failed) => {
      this._state = state;
      this._failed = !!failed;
      this._onState();
      this._render();
    });
    this._loadShortcuts(key);
  }

  // The pinned folders (HomeLayout.shortcuts); an answer that arrives after the box changed is dropped.
  async _loadShortcuts(key) {
    try {
      const answer = await call(this._hass, this._target, "home/get");
      if (key !== this._feedKey) return;
      const all = Array.isArray(answer?.layout?.shortcuts) ? answer.layout.shortcuts.filter((x) => x && typeof x.path === "string") : [];
      this._homeShortcuts = all;
      this._shortcuts = all.filter((x) => !x.path.startsWith("kodi://"));
    } catch {
      if (key !== this._feedKey) return;
      this._shortcuts = [];
      this._homeShortcuts = [];
    }
    this._render();
  }

  // Pin and Unpin: read the layout, change its shortcuts, save with the revision it was read at; a conflict (someone saved in
  // between) reads again and retries once. Pins belong to the box (C1), so every card and the dashboard show the same ones.
  async _editShortcuts(change) {
    const key = this._feedKey;
    const hass = this._hass;
    const target = this._target;
    if (!hass || !target) return;
    for (let attempt = 0; ; attempt++) {
      const got = await call(hass, target, "home/get");
      const layout = got?.layout || { version: 1, rows: [], shortcuts: [], pinned: [] };
      const shortcuts = change(Array.isArray(layout.shortcuts) ? layout.shortcuts : []);
      try {
        const saved = await call(hass, target, "home/set", { layout: { ...layout, shortcuts }, revision: got?.revision ?? 0 });
        if (key !== this._feedKey) return;
        const list = Array.isArray(saved?.layout?.shortcuts) ? saved.layout.shortcuts : shortcuts;
        this._homeShortcuts = list.filter((x) => x && typeof x.path === "string");
        this._shortcuts = this._homeShortcuts.filter((x) => !x.path.startsWith("kodi://"));
        this._render();
        return;
      } catch (err) {
        if (err?.code === "conflict" && attempt === 0) continue;
        throw err;
      }
    }
  }

  // Continue watching and Next episodes, read when the box is idle (again after each stop).
  async _loadIdle() {
    const key = this._feedKey;
    const read = async (path) => {
      try {
        const answer = await call(this._hass, this._target, "browse", { path, limit: 12 });
        return (answer?.items || []).filter((x) => x?.playable);
      } catch {
        return [];
      }
    };
    const [cont, next] = await Promise.all([read("kodi://continue"), read("kodi://next_episodes")]);
    if (key !== this._feedKey) return;
    this._idle = { cont, next, loaded: true };
    this._render();
  }

  // Which screen shows: it follows playback when `auto_switch` is on.
  _onState() {
    const playing = hasItem(this._state);
    const cfg = this._config;
    const tabs = cfg.tabs;
    if (this._prevPlaying === undefined) {
      this._prevPlaying = playing;
      if (this._screen === null) {
        if (cfg.layout === "tabs") this._screen = playing && cfg.auto_switch && tabs.includes("now") ? "now" : tabs[0];
        else this._screen = playing && cfg.auto_switch ? "now" : "remote";
      }
    } else if (playing !== this._prevPlaying) {
      this._prevPlaying = playing;
      if (cfg.auto_switch && (playing || ["now", "tracks"].includes(this._screen))) {
        this._screen = playing ? "now" : tabs.includes("remote") || cfg.layout === "faces" ? "remote" : tabs[0];
      }
    }
    if (playing) this._idleFor = "";
    else if (this._state?.available && this._idleFor !== this._feedKey) {
      this._idleFor = this._feedKey;
      this._loadIdle();
    }
  }

  async _build() {
    if (this._built) return;
    this._built = true;
    const root = this.shadowRoot;
    root.innerHTML = `<div class="ks ks-card kk-card"><div class="ks-head kk-head"></div>
      <div class="ks-tabs kk-tabs" role="tablist" aria-label="Kodi" hidden></div>
      <div class="kk-status"></div><div class="kk-kb"></div>
      <div class="kk-body" hidden>
        <div class="kk-left"><div class="kk-pane kk-p-now"></div><div class="kk-pane kk-p-tracks"></div><div class="kk-pane kk-p-library kk-panel"></div><div class="kk-pane kk-p-search kk-panel"></div></div>
        <div class="kk-rem"><div class="kk-pane kk-p-remote"><div class="kk-s-strip"></div><div class="kk-s-pins"></div><div class="kk-s-pad"></div><div class="kk-s-keys"></div><div class="kk-s-vol"></div></div></div>
      </div><div class="kk-dock" hidden></div></div>`;
    this._el = root.firstElementChild;
    const q = (sel) => this._el.querySelector(sel);
    this._sheet = new KeyboardSheet(this._el, this._el.querySelector(".kk-kb"), () => (this._state?.available ? this._view : null), () => (this._typing = false));
    this._p = { now: q(".kk-p-now"), tracks: q(".kk-p-tracks"), library: q(".kk-p-library"), search: q(".kk-p-search"), remote: q(".kk-p-remote") };
    this._slot = Object.fromEntries(["strip", "pins", "pad", "keys", "vol"].map((n) => [n, q(`.kk-s-${n}`)]));
    await adoptStyles(root, `${SEARCH_CSS}${CSS}${KEYBOARD_CSS}`);
    this._tabs = {
      library: new SearchTab(this._p.library, this._view, "library"),
      search: new SearchTab(this._p.search, this._view, "search"),
    };
    this._el.addEventListener("click", (event) => this._click(event));
    this._el.addEventListener("keydown", (event) => this._tabKey(event));
    // Transport and bars act inside the Now pane only, so a result's "Play next" in Search never skips on the TV.
    bindNow(this._p.now, () => (this._state ? this._view : null), () => this._render());
    this._stopRepeat = bindRemote(this._el, () => (this._state?.available ? this._view : null));
    this._observe();
    this._render();
  }

  // ---------- navigation ----------

  _go(screen) {
    if (screen === this._screen) return;
    this._screen = screen;
    this._render();
  }

  // Where the back arrow goes, and what it is called; null at the home view.
  _back() {
    const s = this._screen;
    if (s === "tracks") return { to: "now", label: "Now" };
    if (this._wide) return s === "library" || s === "search" ? { to: "remote", label: "Remote" } : null;
    if (this._config.layout === "tabs") return null;
    return s === "remote" ? null : { to: "remote", label: "Remote" };
  }

  // The pane the left (or only) column shows.
  _main() {
    const s = this._screen || "remote";
    return this._wide ? (LEFT.includes(s) ? s : "now") : s;
  }

  _tabsNow() {
    const tabs = this._config.tabs;
    return !hasItem(this._state) && this._config.idle_now === "hide" ? tabs.filter((t) => t !== "now") : tabs;
  }

  _click(event) {
    const tab = event.target.closest("[data-tab]");
    if (tab) return this._go(tab.dataset.tab);
    const play = event.target.closest("[data-play]");
    if (play) return this._playTile(play.dataset.play);
    const b = event.target.closest("[data-btn]");
    if (b) return this._button(b.dataset.btn);
    const act = event.target.closest(".kk-p-now [data-act], .kk-p-tracks [data-act]");
    if (act && this._state) handleStreams(this._view, act);
  }

  _button(id) {
    const s = this._state;
    const p = s?.player;
    if (id === "back") return this._go(this._back()?.to || "remote");
    if (["now", "library", "search"].includes(id)) return this._go(id);
    if (id === "pin") return this._go("library");
    if (id === "resume") return this._playItem(this._idle.cont[0], true);
    if (id === "power") return this._power();
    if (!s?.available) return;
    if (id === "keyboard") {
      this._typing = true;
      return this._render(true);
    }
    if (id === "subtitles") return this._send("subtitles_on", !p?.subtitles_on);
    if (id === "playpause") return this._send("play_pause");
    if (id === "audio") return this._send("audio_stream", "next");
    if (id === "stop") return this._send("stop");
    if (id === "queue") return this._send("activate_window", { window: "videoplaylist" });
  }

  _tabKey(event) {
    const button = event.target.closest?.(".kk-tabs [role=tab]");
    if (!button || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    const ids = this._tabsNow();
    const at = ids.indexOf(button.dataset.tab);
    const rtl = getComputedStyle(this._el).direction === "rtl";
    const step = event.key === "ArrowRight" ? (rtl ? -1 : 1) : event.key === "ArrowLeft" ? (rtl ? 1 : -1) : 0;
    const to = event.key === "Home" ? 0 : event.key === "End" ? ids.length - 1 : (at + step + ids.length) % ids.length;
    event.preventDefault();
    this._go(ids[to]);
    this._el.querySelector(`.kk-tabs [data-tab=${ids[to]}]`)?.focus();
  }

  _playTile(code) {
    const list = code[0] === "c" ? this._idle.cont : this._idle.next;
    this._playItem(list.find((x) => String(x.id) === code.slice(1)), code[0] === "c" ? true : undefined);
  }

  async _playItem(item, resume) {
    const ref = item && refOf(item);
    if (!ref || !this._target) return;
    try {
      await call(this._hass, this._target, "play", { item: ref, mode: "now", ...(resume === undefined ? {} : { resume }) });
    } catch (err) {
      this._toast(err);
    }
  }

  _power() {
    if (!this._hass) return;
    this._hass.callService("media_player", this._isOff() ? "turn_on" : "turn_off", { entity_id: this._config.entity });
  }

  // ---------- header ----------

  _name() {
    return this._config.name || this._hass?.states?.[this._config.entity]?.attributes?.friendly_name || "Kodi";
  }

  _isOff() {
    const s = this._state;
    return !s || !s.available || s.player?.state === "off";
  }

  _stateLine() {
    const s = this._state;
    if (!this._target) return "Not a Kodi entity";
    if (!s) return this._failed ? "Not reachable" : "Connecting";
    if (this._isOff()) return "Off · not reachable";
    const p = s.player || {};
    const word = { playing: "Playing", buffering: "Buffering", paused: "Paused", idle: "Idle" }[p.state] || p.state;
    if (p.state === "idle" || !p.item) return `${word} · Nothing playing`;
    const src = sourceName(p.item.source);
    return [word, src && src !== "Library" ? src : ""].filter(Boolean).join(" · ");
  }

  _renderHead() {
    if (!this._el) return;
    const off = this._isOff();
    this._el.classList.toggle("is-off", off);
    this._el.classList.toggle("collapse-off", normalizeConfig(this._config).when_off === "collapse");
    const head = this._el.querySelector(".kk-head");
    head.classList.toggle("is-off", off);
    const back = this._back();
    const iconSide = back
      ? `<button class="kk-back" data-btn="back" aria-label="Back to ${back.label}">${ic("arrowLeft", 24)}</button>`
      : `<span class="icon">${ic("kodi", 24)}</span>`;
    const tools = this._config.layout === "tabs" && !this._wide ? "" : `<button class="ks-ib" data-btn="search" aria-label="Search">${ic("magnify", 24)}</button>
      <button class="ks-ib" data-btn="library" aria-label="Library">${ic("viewGrid", 24)}</button>`;
    const html = `${iconSide}<div class="name"><b dir="auto">${esc(this._name())}</b><span dir="auto">${esc(this._stateLine())}</span></div>${tools}
      <button class="ks-power${off ? "" : " on"}" data-btn="power" aria-label="${off ? "Turn on" : "Turn off"}">${ic("power")}</button>`;
    if (html === this._headHtml) return;
    const focused = head.contains(this.shadowRoot.activeElement) ? this.shadowRoot.activeElement : null;
    const wanted = focused?.dataset.btn;
    head.innerHTML = html;
    this._headHtml = html;
    if (focused) (head.querySelector(`[data-btn=${wanted}]`) || head.querySelector("[data-btn]"))?.focus();
  }

  // ---------- render ----------

  // Set an element's HTML only when it changed, so a press in progress or text being typed is never replaced.
  _fill(el, html, key = html) {
    if (el._key === key) return;
    el._key = key;
    el.innerHTML = html;
  }

  _fillTabs(bar, ids) {
    const key = ids.join();
    if (bar._ids !== key) {
      bar._ids = key;
      bar.innerHTML = ids.map((id) => `<button role="tab" data-tab="${id}">${TAB_LABELS[id]}</button>`).join("");
    }
    const current = this._screen === "tracks" ? "now" : this._screen;
    for (const button of bar.children) {
      const on = button.dataset.tab === current;
      button.setAttribute("aria-selected", String(on));
      button.tabIndex = on ? 0 : -1;
    }
  }

  _render(focusKeyboard = false) {
    if (!this._el || !this._p) return;
    if (this._screen === null) this._screen = this._config.layout === "tabs" ? this._config.tabs[0] : "remote";
    const card = this._el;
    const cfg = this._config;
    const s = this._state;
    const tabsNarrow = cfg.layout === "tabs" && !this._wide;
    if (tabsNarrow) {
      const ids = this._tabsNow();
      if (this._screen !== "tracks" && !ids.includes(this._screen)) this._screen = ids.includes("remote") ? "remote" : ids[0];
    }
    card.dataset.layout = cfg.layout;
    card.dataset.screen = this._screen;
    card.dataset.main = this._main();
    card.dataset.poster = cfg.show.poster ? "1" : "0";
    card.dataset.times = cfg.show.times ? "1" : "0";
    card.dataset.volume = cfg.show.volume ? "1" : "0";
    card.classList.toggle("is-wide", this._wide);
    if (cfg.show.clock) delete this._p.now.dataset.noEnds;
    else this._p.now.dataset.noEnds = "1";
    this._renderHead();

    const tabs = card.querySelector(".kk-tabs");
    tabs.hidden = !tabsNarrow;
    if (tabsNarrow) this._fillTabs(tabs, this._tabsNow());

    const note = (cls, icon, text) => `<div class="ks-note ${cls}">${ic(icon, 16)}<span>${esc(text)}</span></div>`;
    let status = "";
    if (!this._target) status = note("error", "alertCircleOutline", `${cfg.entity} is not a Kodi player.`);
    else if (!s) {
      status = this._failed
        ? note("error", "alertCircleOutline", "Could not reach Home Assistant.")
        : `<div class="ks-skel"></div><div class="ks-skel"></div><div class="ks-skel"></div>`;
    } else if (this._isOff()) status = note("kk-off", "informationOutline", "Kodi is not reachable. Turn it on or check the network.");
    this._fill(card.querySelector(".kk-status"), status);
    const show = !!this._target && !!s;
    card.querySelector(".kk-body").hidden = !show;
    const dock = card.querySelector(".kk-dock");
    dock.hidden = !show || tabsNarrow;
    if (!show) {
      this._sheet?.sync({});
      return;
    }
    if (this._isOff()) this._stopRepeat?.();

    this._renderKeyboard(focusKeyboard);
    const player = s.player || {};
    const video = player.player?.type === "video" && !!player.item && player.state !== "idle";
    const has = { video, player: hasItem(s) };
    this._renderNow(video);
    this._renderTracks(video);
    this._renderRemote(has, tabsNarrow);
    this._fill(dock, renderDock(cfg.buttons, has), `${cfg.buttons}|${has.video}|${has.player}`);
    // The Library and Search panes learn when they become the visible one.
    const main = this._main();
    for (const id of ["library", "search"]) {
      const tab = this._tabs?.[id];
      if (!tab) continue;
      const on = main === id;
      if (on && !this._shown?.[id]) tab.show();
      (this._shown ||= {})[id] = on;
      if (on) tab.refresh();
    }
    this._tick();
  }

  _renderNow(video) {
    const s = this._state;
    const pane = this._p.now;
    if (pane.querySelector("[data-drag]")) return;
    if (this._isOff()) return this._fill(pane, "");
    if (!hasItem(s)) return this._fill(pane, renderIdle(this._idle), JSON.stringify(["idle", this._idle]));
    const html = renderNow(this._view) + (video ? renderAudioGroup(this._view) + renderSubsGroup(this._view) : "");
    this._fill(pane, html);
    tickNow(pane, this._view);
  }

  _renderTracks(video) {
    const p = this._state.player;
    const html = video && (p.audio_streams?.length || p.subtitles?.length)
      ? `<div class="kk-tracks">${renderTracks(this._view)}</div>`
      : `<div class="ks-note">${ic("informationOutline", 16)}<span>Tracks appear when a video plays.</span></div>`;
    this._fill(this._p.tracks, html);
  }

  _renderRemote(has, tabsNarrow) {
    const s = this._state;
    const cfg = this._config;
    const faces = cfg.layout === "faces" && !this._wide;
    const resume = this._idle.cont[0];
    this._slot.strip.hidden = !faces;
    this._fill(this._slot.strip, faces ? renderStrip(s.player, resume) : "", faces ? JSON.stringify([s.player?.item?.id, s.player?.item?.title, s.player?.state, resume?.id]) : "");
    this._fill(this._slot.pins, renderPins(this._shortcuts, !tabsNarrow));
    this._fill(this._slot.pad, renderPad());
    this._fill(this._slot.keys, tabsNarrow ? renderKeysList(cfg.buttons, has) : renderKeys3(has));
    // The volume row is built once and painted in place, so a held volume key keeps its button.
    this._fill(this._slot.vol, `<div class="kk-vol-row">${renderVolume(s.volume)}</div>`, "vol");
    paintVolume(this._slot.vol, s.volume);
    this._slot.vol.classList.add("kk-vol");
  }

  // Kodi's own prompt and the Keyboard button's: the keyboard sheet; in the narrow Tabs layout the prompt group above the panes.
  _renderKeyboard(focus) {
    const asked = !this._isOff() && this._state?.keyboard ? this._state.keyboard : null;
    const local = !asked && this._typing && !this._isOff();
    if (!local) this._typing = false;
    this._sheet.sync({ asked, local, focus, group: this._config.layout === "tabs" && !this._wide });
  }

  _tick() {
    const s = this._state;
    if (!this._el || !s) return;
    if (hasItem(s)) {
      tickNow(this._p.now, this._view);
      const i = this._slot.strip.querySelector(".kk-strip-prog i");
      const p = s.player;
      if (i && p.duration) i.style.width = `${(Math.min(p.duration, this._pos()) / p.duration) * 100}%`;
    }
  }

  _pos() {
    const p = this._state.player;
    const speed = p.state === "playing" ? p.speed || 0 : 0;
    return (p.position || 0) + (speed * (this._feed?.elapsed ?? 0)) / 1000;
  }
}

if (!customElements.get("kodi-card")) customElements.define("kodi-card", KodiCard);
window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === "kodi-card")) {
  window.customCards.push({
    type: "kodi-card",
    name: "Kodi",
    description: "Remote, now playing, library and search for one Kodi box in one card",
    preview: false,
  });
}
