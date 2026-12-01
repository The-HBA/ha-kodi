// <kodi-remote-card>: D-pad, keys, volume, pinned-folder shortcuts and Kodi's keyboard prompt for one Kodi box.
// Plain ES module, no build step. Prefix krc- (docs/contracts.md, C4); tab content lives in card/.
import "./kodi-remote-card-editor.js";
import { ic } from "./shared/icons.js";
import { esc } from "./shared/format.js";
import { adoptStyles } from "./shared/styles.js";
import { call, control, targetOf } from "./shared/api.js";
import { KodiFeed } from "./shared/state.js";
import { bindRemote, paintVolume, renderPad, renderShortcuts, renderVolume } from "./card/remote.js";
import { bindKeyboard, keyboardKey, renderKeyboard } from "./card/keyboard.js";

const CSS = `
:host { display:block; }
.krc-card { gap:var(--kr-s3); }
.krc-head .name b, .krc-head .name span { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; display:block; }
.krc-pane.ks-pane { height:auto; overflow:visible; }
.krc-card [hidden] { display:none; }
.krc-status:empty, .krc-body > :empty { display:none; }
.krc-card .ks-field input:focus-visible { outline:none; }
.krc-body { display:flex; flex-direction:column; gap:var(--kr-s3); }
.krc-pane button { touch-action:manipulation; user-select:none; -webkit-user-select:none; }
.krc-pane .ks-short button { min-width:0; }
.krc-pane .ks-short button .ks-ell { flex:1; text-align:start; }
.krc-pane .ks-ib { flex:none; }
.krc-pane .ks-vol .sl { touch-action:none; }
.kc-keyboard-row { display:flex; gap:var(--kr-s2); justify-content:flex-end; }
.kc-keyboard .ks-field input { text-align:start; }
.krc-card.is-off .ks-pane > :not(.ks-note) { opacity:.35; pointer-events:none; }
`;

const TABS = [["remote", "Remote"]];

class KodiRemoteCard extends HTMLElement {
  static getConfigElement() {
    return document.createElement("kodi-remote-card-editor");
  }

  static getStubConfig(hass) {
    const ids = Object.keys(hass?.states || {}).filter((id) => id.startsWith("media_player."));
    const own = ids.find((id) => hass.entities?.[id]?.platform === "kodi_remote");
    return { type: "custom:kodi-remote-card", entity: own || ids[0] || "" };
  }

  constructor() {
    super();
    this._tab = "remote";
    this._state = null;
    this._feed = null;
    this._feedKey = "";
    this._failed = false;
    this._shortcuts = [];
    this._slots = {};
    this.attachShadow({ mode: "open" });
  }

  setConfig(config) {
    if (!config?.entity) throw new Error("Choose a Kodi media player entity");
    this._config = { ...config };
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
    return 8;
  }

  connectedCallback() {
    this._connect();
  }

  disconnectedCallback() {
    this._stopFeed();
    this._stopRepeat?.();
    clearTimeout(this._errTimer);
  }

  _stopFeed() {
    this._feed?.stop();
    this._feed = null;
    this._feedKey = "";
  }

  // The object the tab modules work with; getters keep it current.
  get _view() {
    if (!this._viewObj) {
      const card = this;
      this._viewObj = {
        get hass() { return card._hass; },
        get state() { return card._state; },
        get target() { return card._target; },
        get shortcuts() { return card._shortcuts; },
        send: (action, value) => card._send(action, value),
      };
    }
    return this._viewObj;
  }

  _send(action, value) {
    if (!this._target || !this._hass) return Promise.resolve();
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
    this._shortcuts = [];
    this._stopRepeat?.();
    if (!target) {
      this._render();
      return;
    }
    this._feed = new KodiFeed(this._hass, target, (state, failed) => {
      this._state = state;
      this._failed = !!failed;
      this._render();
    });
    this._loadShortcuts(key);
  }

  // The pinned folders (HomeLayout.shortcuts); an answer that arrives after the box changed is dropped.
  async _loadShortcuts(key) {
    try {
      const answer = await call(this._hass, this._target, "home/get");
      if (key !== this._feedKey) return;
      this._shortcuts = Array.isArray(answer?.layout?.shortcuts) ? answer.layout.shortcuts.filter((x) => !String(x?.path || "").startsWith("kodi_remote://")) : [];
    } catch {
      if (key !== this._feedKey) return;
      this._shortcuts = [];
    }
    this._render();
  }

  async _build() {
    if (this._built) return;
    this._built = true;
    const root = this.shadowRoot;
    root.innerHTML = `<div class="ks ks-card krc-card"><div class="ks-head krc-head"></div>
      <div class="ks-tabs krc-tabs" role="tablist" hidden></div>
      <div class="ks-pane krc-pane"><div class="krc-status"></div><div class="krc-body" hidden>
        <div class="krc-kb"></div><div class="krc-short"></div><div class="krc-pad"></div><div class="krc-vol"></div></div></div></div>`;
    this._el = root.firstElementChild;
    this._slots = Object.fromEntries(["status", "kb", "short", "pad", "vol", "body"].map((n) => [n, this._el.querySelector(`.krc-${n}`)]));
    await adoptStyles(root, CSS);
    this._el.addEventListener("click", (event) => this._click(event));
    this._stopRepeat = bindRemote(this._el, () => (this._state?.available ? this._view : null));
    bindKeyboard(this._el, () => (this._state ? this._view : null));
    this._render();
  }

  _click(event) {
    const power = event.target.closest("[data-act=power]");
    if (power && this._state) this._power();
  }

  _power() {
    const on = this._state?.available && this._state.player?.state !== "off";
    this._hass.callService("media_player", on ? "turn_off" : "turn_on", { entity_id: this._config.entity });
  }

  _name() {
    return this._config.name || this._hass?.states?.[this._config.entity]?.attributes?.friendly_name || "Kodi";
  }

  _isOff() {
    const s = this._state;
    return !s || !s.available || s.player?.state === "off";
  }

  _stateLine() {
    const s = this._state;
    if (!this._target) return "Not a Kodi Remote entity";
    if (!s) return this._failed ? "Not reachable" : "Connecting";
    if (this._isOff()) return "Off · not reachable";
    const p = s.player || {};
    const word = { playing: "Playing", buffering: "Buffering", paused: "Paused", idle: "Idle" }[p.state] || p.state;
    return p.item?.title && p.state !== "idle" ? `${word} · ${p.item.title}` : word;
  }

  _renderHead() {
    if (!this._el) return;
    const off = this._isOff();
    this._el.classList.toggle("is-off", off);
    const head = this._el.querySelector(".krc-head");
    head.classList.toggle("is-off", off);
    const html = `<span class="icon">${ic("remote", 24)}</span>
      <div class="name"><b dir="auto">${esc(this._name())}</b><span class="krc-state" dir="auto">${esc(this._stateLine())}</span></div>
      <button class="ks-power${off ? "" : " on"}" data-act="power" aria-label="${off ? "Turn on" : "Turn off"}">${ic("power")}</button>`;
    if (html !== this._headHtml) {
      head.innerHTML = html;
      this._headHtml = html;
    }
    const note = this._el.querySelector(".krc-error");
    if (this._error && !note) {
      head.insertAdjacentHTML("afterend", `<div class="ks-note error krc-error" role="alert">${ic("alertCircleOutline", 16)}<span>${esc(this._error)}</span></div>`);
    } else if (!this._error && note) note.remove();
    else if (note) note.querySelector("span").textContent = this._error;
  }

  // Set a slot's HTML only when it changed, so a press in progress or text being typed is never replaced.
  _fill(slot, html, key = html) {
    const el = this._slots[slot];
    if (el._key === key) return;
    el._key = key;
    el.innerHTML = html;
  }

  _render() {
    if (!this._el || !this._slots.body) return;
    this._renderHead();
    const tabs = this._el.querySelector(".krc-tabs");
    tabs.hidden = TABS.length < 2;
    const s = this._state;
    const note = (cls, icon, text) => `<div class="ks-note ${cls}">${ic(icon, 16)}<span>${esc(text)}</span></div>`;
    let status = "";
    if (!this._target) status = note("error", "alertCircleOutline", `${this._config.entity} is not a Kodi Remote player.`);
    else if (!s) {
      status = this._failed
        ? note("error", "alertCircleOutline", "Could not reach Home Assistant.")
        : `<div class="ks-skel"></div><div class="ks-skel"></div><div class="ks-skel"></div>`;
    } else if (this._isOff()) status = note("krc-off", "informationOutline", "Kodi is not reachable. Turn it on or check the network.");
    this._fill("status", status);
    const show = !!this._target && !!s;
    this._slots.body.hidden = !show;
    if (!show) return;
    if (this._isOff()) this._stopRepeat?.();
    const asking = !this._isOff() && s.keyboard;
    this._fill("kb", asking ? renderKeyboard(s.keyboard) : "", asking ? keyboardKey(s.keyboard) : "");
    this._fill("short", asking ? "" : renderShortcuts(this._shortcuts));
    this._fill("pad", renderPad());
    // The volume row is built once and painted in place, so a held volume key keeps its button.
    this._fill("vol", renderVolume(s.volume), "vol");
    paintVolume(this._slots.vol, s.volume);
  }
}

if (!customElements.get("kodi-remote-card")) customElements.define("kodi-remote-card", KodiRemoteCard);
window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === "kodi-remote-card")) {
  window.customCards.push({
    type: "kodi-remote-card",
    name: "Kodi remote",
    description: "D-pad, keys, volume, pinned folders and Kodi's text prompt for one Kodi box",
    preview: false,
  });
}
