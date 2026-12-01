// <kodi-remote-card-editor>: choose the Kodi player the remote card is tied to.
import { esc } from "./shared/format.js";
import { adoptStyles } from "./shared/styles.js";

const CSS = `
:host { display:block; }
.krc-ed { display:flex; flex-direction:column; gap:var(--kr-s4); padding:var(--kr-s2) 0; }
.krc-ed label { display:flex; flex-direction:column; gap:var(--kr-s1); font-size:var(--kr-t-s); color:var(--kr-text-2); }
.krc-ed select, .krc-ed input { height:48px; padding:0 var(--kr-s3); font:inherit; font-size:var(--kr-t-m); color:var(--kr-text);
  background:var(--kr-field); border:0; border-bottom:1px solid var(--kr-text-2); border-radius:var(--kr-ir) var(--kr-ir) 0 0; }
`;

class KodiRemoteCardEditor extends HTMLElement {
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
    const own = ids.filter((id) => this._hass.entities?.[id]?.platform === "kodi_remote");
    return own.length ? own : ids;
  }

  _render() {
    const players = this._players();
    const current = this._config.entity || "";
    const options = [...new Set([...(current ? [current] : []), ...players])];
    const name = (id) => this._hass?.states?.[id]?.attributes?.friendly_name || id;
    this.shadowRoot.innerHTML = `<div class="ks krc-ed">
      <label>Kodi player
        <select class="krc-ed-entity">${current ? "" : `<option value="">Choose a player</option>`}${options
          .map((id) => `<option value="${esc(id)}"${id === current ? " selected" : ""}>${esc(name(id))} (${esc(id)})</option>`)
          .join("")}</select></label>
      <label>Name (optional)<input class="krc-ed-name" type="text" value="${esc(this._config.name || "")}"></label></div>`;
    const root = this.shadowRoot;
    root.querySelector(".krc-ed-entity").addEventListener("change", (e) => this._set("entity", e.target.value));
    root.querySelector(".krc-ed-name").addEventListener("change", (e) => this._set("name", e.target.value.trim()));
  }

  _set(key, value) {
    const config = { ...this._config };
    if (value === "" || value === undefined) delete config[key];
    else config[key] = value;
    this._config = config;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
  }
}

if (!customElements.get("kodi-remote-card-editor")) customElements.define("kodi-remote-card-editor", KodiRemoteCardEditor);
