// <kodi-card-editor>: the Kodi card's settings, first version: the Kodi player, a name and the layout.
// P3.S8 adds Show, Buttons and the pinned folders.
import { esc } from "./shared/format.js";
import { adoptStyles } from "./shared/styles.js";

const CSS = `
:host { display:block; }
.kk-ed { display:flex; flex-direction:column; gap:var(--kr-s4); padding:var(--kr-s2) 0; }
.kk-ed label, .kk-ed .lab { display:flex; flex-direction:column; gap:var(--kr-s1); font-size:var(--kr-t-s); color:var(--kr-text-2); }
.kk-ed select, .kk-ed input { height:48px; padding:0 var(--kr-s3); font:inherit; font-size:var(--kr-t-m); color:var(--kr-text);
  background:var(--kr-field); border:0; border-bottom:1px solid var(--kr-text-2); border-radius:var(--kr-ir) var(--kr-ir) 0 0; }
.kk-ed .ks-seg { --n:2; }
.kk-ed .ks-note { color:var(--kr-text-2); }
`;

const LAYOUTS = [["faces", "Two faces"], ["tabs", "Tabs"]];

class KodiCardEditor extends HTMLElement {
  constructor() {
    super();
    this._config = {};
    this.attachShadow({ mode: "open" });
    this._ready = adoptStyles(this.shadowRoot, CSS);
  }

  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._render();
  }

  _players() {
    const ids = Object.keys(this._hass?.states || {}).filter((id) => id.startsWith("media_player."));
    const own = ids.filter((id) => this._hass.entities?.[id]?.platform === "kodi");
    return own.length ? own : ids;
  }

  _render() {
    const players = this._players();
    const current = this._config.entity || "";
    const options = [...new Set([...(current ? [current] : []), ...players])];
    const name = (id) => this._hass?.states?.[id]?.attributes?.friendly_name || id;
    const layout = this._config.layout === "tabs" ? "tabs" : "faces";
    this.shadowRoot.innerHTML = `<div class="ks kk-ed">
      <label>Kodi player
        <select class="kk-ed-entity">${current ? "" : `<option value="">Choose a player</option>`}${options
          .map((id) => `<option value="${esc(id)}"${id === current ? " selected" : ""}>${esc(name(id))} (${esc(id)})</option>`)
          .join("")}</select></label>
      <label>Name (optional)<input class="kk-ed-name" type="text" value="${esc(this._config.name || "")}"></label>
      <div class="lab" id="kk-ed-layout">Layout on a phone
        <div class="ks-seg" role="group" aria-labelledby="kk-ed-layout">${LAYOUTS.map(
          ([id, label]) => `<button data-layout="${id}" aria-pressed="${id === layout}">${label}</button>`,
        ).join("")}</div></div>
      <div class="ks-note">A wide card (a tablet, an unfolded phone) shows now playing and the remote side by side in both layouts.</div></div>`;
    const root = this.shadowRoot;
    root.querySelector(".kk-ed-entity").addEventListener("change", (e) => this._set("entity", e.target.value));
    root.querySelector(".kk-ed-name").addEventListener("change", (e) => this._set("name", e.target.value.trim()));
    root.querySelectorAll("[data-layout]").forEach((b) => b.addEventListener("click", () => this._set("layout", b.dataset.layout === "faces" ? undefined : "tabs")));
  }

  // Only what differs from the default is written to the YAML.
  _set(key, value) {
    const config = { ...this._config };
    if (value === "" || value === undefined) delete config[key];
    else config[key] = value;
    this._config = config;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
    this._render();
  }
}

if (!customElements.get("kodi-card-editor")) customElements.define("kodi-card-editor", KodiCardEditor);
