// <kodi-media-card>: now playing, transport, volume, audio and subtitle choice for one Kodi box.
// Plain ES module, no build step. Prefix kmc- (docs/contracts.md, C4); tabs live in card/.
import "./kodi-media-card-editor.js";
import { ic } from "./shared/icons.js";
import { esc, sourceName } from "./shared/format.js";
import { adoptStyles } from "./shared/styles.js";
import { control, targetOf } from "./shared/api.js";
import { KodiFeed } from "./shared/state.js";
import { bindNow, renderNow, tickNow } from "./card/now.js";
import { closeSearch, handleStreams, renderAudioGroup, renderSubsGroup, renderTracks } from "./card/streams.js";

const CSS = `
:host { display:block; }
.kmc-card { gap:var(--kr-s3); }
.kmc-head-state { display:block; }
.kmc-head .name b, .kmc-head .name span { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; display:block; }
.kmc-pane .ks-grp .ks-gh .link { min-height:24px; }
.kmc-pane .ks-ib { flex:none; }
.kmc-tracks { display:flex; flex-direction:column; gap:var(--kr-s3); }
.kmc-pane .ks-vol .sl { touch-action:none; }
.kmc-pane .ks-prog .trk { touch-action:none; cursor:pointer; }
.kc-now-noart { display:block; }
.ks-seg button small { max-width:100%; overflow:hidden; text-overflow:ellipsis; }
.kmc-pane .ks-ib:disabled { opacity:.38; }
.ks-li { width:100%; text-align:start; }
.ks-tabs button { font-size:var(--kr-t-m); }
.kmc-pane.ks-pane { overflow-y:auto; overscroll-behavior:contain; }
dialog.ks-sheet.bottom { color:var(--kr-text); }
`;

const TABS = [
  ["playing", "Playing"],
  ["tracks", "Tracks"],
];

class KodiMediaCard extends HTMLElement {
  static getConfigElement() {
    return document.createElement("kodi-media-card-editor");
  }

  static getStubConfig(hass) {
    const ids = Object.keys(hass?.states || {}).filter((id) => id.startsWith("media_player."));
    const own = ids.find((id) => hass.entities?.[id]?.platform === "kodi_remote");
    return { type: "custom:kodi-media-card", entity: own || ids[0] || "" };
  }

  constructor() {
    super();
    this._tab = "playing";
    this._state = null;
    this._feed = null;
    this._feedKey = "";
    this._failed = false;
    this.attachShadow({ mode: "open" });
  }

  setConfig(config) {
    if (!config?.entity) throw new Error("Choose a Kodi media player entity");
    this._config = { ...config };
    if (config.pane_height) this.style.setProperty("--kodi-pane-height", `${Number(config.pane_height)}px`);
    else this.style.removeProperty("--kodi-pane-height");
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
    return 9;
  }

  connectedCallback() {
    this._timer = setInterval(() => this._tick(), 500);
    this._connect();
  }

  disconnectedCallback() {
    clearInterval(this._timer);
    this._feed?.stop();
    this._feed = null;
    this._feedKey = "";
    closeSearch(this._view);
  }

  // The object the tab modules work with; getters keep it current.
  get _view() {
    if (!this._viewObj) {
      const card = this;
      this._viewObj = {
        get hass() { return card._hass; },
        get state() { return card._state; },
        get target() { return card._target; },
        get root() { return card._el; },
        get elapsed() { return card._feed?.elapsed ?? 0; },
        get tz() { return card._hass?.config?.time_zone; },
        send: (action, value) => card._send(action, value),
        tab: (name) => card._setTab(name),
      };
    }
    return this._viewObj;
  }

  _send(action, value) {
    if (!this._target) return Promise.resolve();
    return control(this._hass, this._target, action, value).catch((err) => this._toast(err));
  }

  _toast(err) {
    this._error = err?.message || "That did not work";
    this._renderHead();
    clearTimeout(this._errTimer);
    this._errTimer = setTimeout(() => {
      this._error = "";
      this._renderHead();
    }, 5000);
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
    if (!target) {
      this._render();
      return;
    }
    this._feed = new KodiFeed(this._hass, target, (state, failed) => {
      this._state = state;
      this._failed = !!failed;
      this._render();
    });
  }

  async _build() {
    if (this._built) return;
    this._built = true;
    const root = this.shadowRoot;
    root.innerHTML = `<div class="ks ks-card kmc-card"><div class="ks-head kmc-head"></div>
      <div class="ks-tabs kmc-tabs" role="tablist"></div><div class="ks-pane kmc-pane"></div></div>`;
    this._el = root.firstElementChild;
    await adoptStyles(root, CSS);
    this._el.addEventListener("click", (event) => this._click(event));
    this._el.addEventListener("keydown", (event) => this._tabKey(event));
    bindNow(this._el, () => (this._state ? this._view : null), () => this._render());
    this._render();
  }

  _setTab(name) {
    this._tab = name;
    this._render();
  }

  _click(event) {
    if (event.target.closest("dialog")) return;
    const tab = event.target.closest("[data-tab]");
    if (tab) return this._setTab(tab.dataset.tab);
    const button = event.target.closest("[data-act]");
    if (!button || !this._state) return;
    if (button.dataset.act === "power") return this._power();
    handleStreams(this._view, button);
  }

  _tabKey(event) {
    if (!["ArrowLeft", "ArrowRight"].includes(event.key) || !event.target.closest("[role=tab]")) return;
    const i = TABS.findIndex(([id]) => id === this._tab);
    const next = TABS[(i + (event.key === "ArrowRight" ? 1 : TABS.length - 1)) % TABS.length][0];
    this._setTab(next);
    this._el.querySelector(`[data-tab="${next}"]`)?.focus();
  }

  _power() {
    const on = this._state?.available && this._state.player?.state !== "off";
    this._hass.callService("media_player", on ? "turn_off" : "turn_on", { entity_id: this._config.entity });
  }

  _name() {
    return this._config.name || this._hass?.states?.[this._config.entity]?.attributes?.friendly_name || "Kodi";
  }

  _stateLine() {
    const s = this._state;
    if (!this._target) return "Not a Kodi Remote entity";
    if (!s) return this._failed ? "Not reachable" : "Connecting";
    const p = s.player || {};
    if (!s.available || p.state === "off") return "Off · not reachable";
    const word = { playing: "Playing", buffering: "Buffering", paused: "Paused", idle: "Idle" }[p.state] || p.state;
    const src = p.item ? sourceName(p.item.source) : "";
    return [word, src && src !== "Library" ? src : ""].filter(Boolean).join(" · ");
  }

  _renderHead() {
    if (!this._el) return;
    const s = this._state;
    const off = !s || !s.available || s.player?.state === "off";
    this._el.classList.toggle("is-off", off);
    const head = this._el.querySelector(".kmc-head");
    head.classList.toggle("is-off", off);
    const html = `<span class="icon">${ic("kodi", 24)}</span>
      <div class="name"><b dir="auto">${esc(this._name())}</b><span class="kmc-state">${esc(this._stateLine())}</span></div>
      <button class="ks-power${off ? "" : " on"}" data-act="power" aria-label="${off ? "Turn on" : "Turn off"}">${ic("power")}</button>`;
    if (html !== this._headHtml) {
      head.innerHTML = html;
      this._headHtml = html;
    }
    const note = this._el.querySelector(".kmc-error");
    if (this._error && !note) {
      head.insertAdjacentHTML("afterend", `<div class="ks-note error kmc-error" role="alert">${ic("alertCircleOutline", 16)}<span>${esc(this._error)}</span></div>`);
    } else if (!this._error && note) note.remove();
    else if (note) note.querySelector("span").textContent = this._error;
  }

  _render() {
    if (!this._el) return;
    if (this._el.querySelector("[data-drag]")) return;
    this._renderHead();
    const tabs = this._el.querySelector(".kmc-tabs");
    tabs.innerHTML = TABS.map(
      ([id, label]) => `<button role="tab" data-tab="${id}" aria-selected="${this._tab === id}" tabindex="${this._tab === id ? 0 : -1}">${label}</button>`,
    ).join("");
    const pane = this._el.querySelector(".kmc-pane");
    const s = this._state;
    let html;
    if (!this._target) {
      html = `<div class="ks-note error">${ic("alertCircleOutline", 16)}<span>${esc(this._config.entity)} is not a Kodi Remote player.</span></div>`;
    } else if (!s) {
      html = this._failed
        ? `<div class="ks-note error">${ic("alertCircleOutline", 16)}<span>Could not reach Home Assistant.</span></div>`
        : `<div class="ks-skel"></div><div class="ks-skel"></div><div class="ks-skel"></div>`;
    } else if (!s.available || s.player?.state === "off") {
      html = `<div class="ks-note kmc-off">${ic("informationOutline", 16)}<span>Kodi is not reachable. Turn it on or check the network.</span></div>`;
    } else if (this._tab === "tracks") {
      html = s.player.player?.type === "video" && (s.player.audio_streams?.length || s.player.subtitles?.length)
        ? `<div class="kmc-tracks">${renderTracks(this._view)}</div>`
        : `<div class="ks-note">${ic("informationOutline", 16)}<span>Tracks appear when a video plays.</span></div>`;
    } else {
      const video = s.player.player?.type === "video" && s.player.item && s.player.state !== "idle";
      html = renderNow(this._view) + (video ? renderAudioGroup(this._view) + renderSubsGroup(this._view) : "");
    }
    pane.innerHTML = html;
    tickNow(this._el, this._view.state ? this._view : { state: null });
  }

  _tick() {
    if (this._el && this._state && this._tab === "playing") tickNow(this._el, this._view);
  }
}

if (!customElements.get("kodi-media-card")) customElements.define("kodi-media-card", KodiMediaCard);
window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === "kodi-media-card")) {
  window.customCards.push({
    type: "kodi-media-card",
    name: "Kodi media player",
    description: "Now playing, transport, volume, audio and subtitle choice for one Kodi box",
    preview: false,
  });
}
