// <kodi-card-editor>: the settings of the Kodi card (DESIGN.md, "Kodi card", Settings): the player, a name, Show,
// the layout and what it does, the buttons, the tabs and the pinned folders of the box.
// Only values that differ from the defaults are written to the YAML. Pins belong to the box (kodi/home/set), never to the YAML.
import { esc } from "./shared/format.js";
import { ic } from "./shared/icons.js";
import { adoptStyles } from "./shared/styles.js";
import { call, targetOf } from "./shared/api.js";
import { BUTTONS, DEFAULT_BUTTONS, SCREENS, normalizeConfig } from "./card/faces.js";
import { iconName } from "./card/remote.js";

const CSS = `
:host { display:block; }
.kk-ed { display:flex; flex-direction:column; gap:var(--kr-s4); padding:var(--kr-s2) 0; }
.kk-ed label, .kk-ed .lab { display:flex; flex-direction:column; gap:var(--kr-s1); font-size:var(--kr-t-s); color:var(--kr-text-2); }
.kk-ed select, .kk-ed input { height:48px; padding:0 var(--kr-s3); font:inherit; font-size:var(--kr-t-m); color:var(--kr-text);
  background:var(--kr-field); border:0; border-bottom:1px solid var(--kr-text-2); border-radius:var(--kr-ir) var(--kr-ir) 0 0; }
.kk-ed .ks-seg { --n:2; }
.kk-ed .ks-note { color:var(--kr-text-2); font-size:var(--kr-t-s); }
.kk-ed h3 { margin:0; font-size:var(--kr-t-m); font-weight:var(--kr-w-medium); color:var(--kr-text); }
.kk-ed .chips { display:flex; flex-wrap:wrap; gap:var(--kr-s2); }
.kk-ed .chips .ks-chip { height:44px; background:transparent; color:var(--kr-text); }
.kk-ed .chips .ks-chip::after { inset:0; }
.kk-ed-sw { display:flex; align-items:center; justify-content:space-between; gap:var(--kr-s3); min-height:var(--kr-target); width:100%; text-align:left; color:var(--kr-text); font-size:var(--kr-t-m); }
.kk-ed-sw i { flex:none; width:40px; height:24px; border-radius:12px; background:var(--kr-ctl); border:1px solid var(--kr-line); position:relative; }
.kk-ed-sw i::after { content:""; position:absolute; top:3px; left:3px; width:16px; height:16px; border-radius:50%; background:var(--kr-text-2); transition:transform .15s; }
.kk-ed-sw[aria-checked="true"] i { background:var(--kr-accent); border-color:transparent; }
.kk-ed-sw[aria-checked="true"] i::after { transform:translateX(16px); background:var(--kr-on-accent); }
.kk-ed-list { list-style:none; margin:0; padding:0; display:flex; flex-direction:column; border:1px solid var(--kr-line); border-radius:var(--kr-r); }
.kk-ed-list > li { display:flex; align-items:center; gap:var(--kr-s1); min-height:var(--kr-target); padding:0 var(--kr-s1); border-bottom:1px solid var(--kr-line); background:var(--kr-card); }
.kk-ed-list > li:last-child { border-bottom:0; }
.kk-ed-list > li.is-off .t { opacity:.5; }
.kk-ed-list > li.is-held { background:var(--kr-sel); box-shadow:inset 0 0 0 2px var(--kr-accent); }
.kk-ed-list .t { flex:1; min-width:0; display:flex; align-items:center; gap:var(--kr-s2); }
.kk-ed-list .h { touch-action:none; cursor:grab; color:var(--kr-text-2); }
.kk-ed-list .ks-ib { flex:none; }
.kk-ed-list .ks-ib[aria-pressed="false"] { color:var(--kr-text-2); }
.kk-ed .ks-btn { align-self:flex-start; height:var(--kr-target); }
.kk-ed-browse { display:flex; flex-direction:column; gap:var(--kr-s2); border:1px solid var(--kr-line); border-radius:var(--kr-r); padding:var(--kr-s2); }
.kk-ed-browse .bar { display:flex; align-items:center; gap:var(--kr-s2); }
.kk-ed-browse .bar b { flex:1; min-width:0; }
.kk-ed-browse .it { display:flex; align-items:center; gap:var(--kr-s2); min-height:var(--kr-target); width:100%; padding:0 var(--kr-s2); text-align:left; color:var(--kr-text); border-radius:var(--kr-ir); }
.kk-ed-browse .it .ks-ell { flex:1; }
.kk-ed-status { color:var(--kr-text-2); font-size:var(--kr-t-s); }
.kk-ed-status.err { color:var(--kr-text); }
.kk-ed-live { position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%); }
`;

const LAYOUTS = [["faces", "Two faces"], ["tabs", "Tabs"]];
const SHOW = [["poster", "Poster"], ["times", "Times and \"ends at\""], ["volume", "Volume"], ["clock", "Clock"]];
const TAB_LABELS = { now: "Now", remote: "Remote", library: "Library", search: "Search" };
const OFF = [["dim", "Shows the buttons, greyed out"], ["collapse", "Collapses to the header"]];
const IDLE = [["show", "Shows what to watch"], ["hide", "Hides the tab"]];
const MAX_PINS = 30;
const same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);

/** "Calibration & Tests" -> "calibration-tests", unique among `taken` (shortcut ids are a-z, 0-9, _ and -). */
function slug(title, taken) {
  const base = String(title).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 56) || "folder";
  let id = base;
  for (let n = 2; taken.has(id); n++) id = `${base}-${n}`;
  return id;
}

class KodiCardEditor extends HTMLElement {
  constructor() {
    super();
    this._config = {};
    this._rows = { buttons: null, tabs: null }; // [{id, on}] in order; hidden rows stay listed so the eye can bring them back
    this._pins = { state: "idle", layout: null, revision: 0, error: "" };
    this._browse = null; // null (closed) or {path, title, parent, items, total, status}
    this._busy = false;
    this._grab = null;
    this.attachShadow({ mode: "open" });
    this._ready = adoptStyles(this.shadowRoot, CSS);
    const root = this.shadowRoot;
    root.addEventListener("click", (e) => this._click(e));
    root.addEventListener("change", (e) => this._change(e));
    root.addEventListener("keydown", (e) => this._keydown(e));
    root.addEventListener("pointerdown", (e) => this._pointerdown(e));
    root.addEventListener("focusout", (e) => {
      // Clicking elsewhere ends a keyboard pick-up (moving a row refocuses its handle at once, so wait a frame).
      if (!this._grab || this._grab.pointer || !e.target.closest?.("[data-handle]")) return;
      setTimeout(() => {
        if (this._grab && !this._grab.pointer && !this.shadowRoot.activeElement?.closest?.("[data-handle]")) this._drop(true);
      }, 50);
    });
  }

  setConfig(config) {
    this._config = { ...config };
    this._syncRows();
    this._render();
    this._loadPins();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) {
      this._render();
      this._loadPins();
    }
  }

  get _eff() {
    return normalizeConfig(this._config);
  }

  // ---------- rows of the two ordered lists ----------

  _syncRows() {
    const eff = this._eff;
    for (const [key, all] of [["buttons", Object.keys(BUTTONS)], ["tabs", SCREENS]]) {
      const prev = this._rows[key];
      const visible = eff[key];
      if (prev && same(prev.filter((r) => r.on).map((r) => r.id), visible)) continue;
      this._rows[key] = visible.map((id) => ({ id, on: true }));
      if (key === "tabs") for (const id of all) if (!visible.includes(id)) this._rows.tabs.push({ id, on: false });
    }
  }

  _label(key, id) {
    return key === "buttons" ? BUTTONS[id].label : TAB_LABELS[id];
  }

  _writeList(key) {
    const ids = this._rows[key].filter((r) => r.on).map((r) => r.id);
    const base = key === "buttons" ? DEFAULT_BUTTONS : SCREENS;
    this._set(key, same(ids, base) ? undefined : ids);
  }

  // ---------- config ----------

  // Only what differs from the default is written to the YAML.
  _set(key, value) {
    const config = { ...this._config };
    if (value === "" || value === undefined) delete config[key];
    else config[key] = value;
    this._config = config;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
    this._render();
    if (key === "entity") this._loadPins();
  }

  _setShow(key, on) {
    const show = { ...(this._config.show && typeof this._config.show === "object" ? this._config.show : {}) };
    if (on) delete show[key];
    else show[key] = false;
    this._set("show", Object.keys(show).length ? show : undefined);
  }

  _players() {
    const ids = Object.keys(this._hass?.states || {}).filter((id) => id.startsWith("media_player."));
    const own = ids.filter((id) => this._hass.entities?.[id]?.platform === "kodi");
    return own.length ? own : ids;
  }

  // ---------- render ----------

  _listHtml(key, title, note) {
    const rows = this._rows[key];
    const onCount = rows.filter((r) => r.on).length;
    return `<div class="lab" id="kk-ed-${key}"><h3>${title}</h3><div class="ks-note">${note}</div></div>
      <ul class="kk-ed-list" data-list="${key}" aria-labelledby="kk-ed-${key}">${rows
        .map((r) => {
          const label = this._label(key, r.id);
          const icon = key === "buttons" ? ic(BUTTONS[r.id].icon, 20) : "";
          return `<li data-id="${r.id}" class="${r.on ? "" : "is-off"}">
            <button class="ks-ib h" data-fk="h-${key}-${r.id}" data-handle aria-label="Move ${esc(label)}, press Space to pick up" aria-pressed="false">${ic("dragVertical", 24)}</button>
            <span class="t">${icon}<span class="ks-ell">${esc(label)}</span></span>
            <button class="ks-ib" data-fk="e-${key}-${r.id}" data-eye="${r.id}" aria-pressed="${r.on}" aria-label="${r.on ? "Hide" : "Show"} ${esc(label)}"${r.on && onCount === 1 ? " disabled" : ""}>${ic(r.on ? "eye" : "eyeOutline", 24)}</button></li>`;
        })
        .join("")}</ul>`;
  }

  _pinsHtml() {
    const p = this._pins;
    const shown = this._shown();
    let body;
    if (!this._config.entity) body = `<div class="kk-ed-status">Choose a Kodi player to see its pinned folders.</div>`;
    else if (p.state === "loading") body = `<div class="kk-ed-status">Loading the pinned folders</div>`;
    else if (p.state === "failed") body = `<div class="kk-ed-status err" role="alert">${esc(p.error || "The pinned folders could not be read.")}</div><button class="ks-btn line" data-pins-retry>Try again</button>`;
    else {
      body = `${shown.length
        ? `<ul class="kk-ed-list" data-list="pins" aria-labelledby="kk-ed-pins">${shown
            .map(
              (s) => `<li data-id="${esc(s.id)}">
            <button class="ks-ib h" data-fk="h-pins-${esc(s.id)}" data-handle aria-label="Move ${esc(s.title)}, press Space to pick up" aria-pressed="false">${ic("dragVertical", 24)}</button>
            <span class="t">${ic(iconName(s.icon), 20)}<span class="ks-ell" dir="auto">${esc(s.title)}</span></span>
            <button class="ks-ib" data-fk="u-${esc(s.id)}" data-unpin="${esc(s.id)}" aria-label="Unpin ${esc(s.title)}"${this._busy ? " disabled" : ""}>${ic("close", 24)}</button></li>`,
            )
            .join("")}</ul>`
        : `<div class="ks-note">Nothing is pinned yet.</div>`}
        ${p.error ? `<div class="kk-ed-status err" role="alert">${esc(p.error)}</div>` : ""}
        ${this._browse ? this._browseHtml() : `<button class="ks-btn line" data-fk="pin-open" data-browse-open>${ic("pinOutline", 20)}Pin a folder: browse Kodi</button>`}`;
    }
    return `<div class="lab" id="kk-ed-pins"><h3>Pinned folders of this box</h3>
      <div class="ks-note">Pins belong to the box: every Kodi card and the dashboard show the same ones. They are not saved in the card.</div></div>${body}`;
  }

  _browseHtml() {
    const b = this._browse;
    const atRoot = b.path == null;
    const items = (b.items || []).filter((i) => i.browsable);
    const pinned = !atRoot && this._shown().some((s) => s.path === b.path);
    return `<div class="kk-ed-browse" role="group" aria-label="Browse Kodi">
      <div class="bar">
        <button class="ks-ib" data-fk="b-back" data-browse-back aria-label="${atRoot ? "Close the browser" : "Back"}">${ic("arrowLeft", 24)}</button>
        <b class="ks-ell" dir="auto">${esc(atRoot ? "Kodi" : b.title || b.path)}</b>
        <button class="ks-btn tone" data-fk="b-pin" data-browse-pin${atRoot || pinned || this._busy ? " disabled" : ""}>${ic(pinned ? "pin" : "pinOutline", 20)}${pinned ? "Pinned" : "Pin this folder"}</button>
      </div>
      ${b.status === "loading" ? `<div class="kk-ed-status">Loading</div>` : ""}
      ${b.status === "failed" ? `<div class="kk-ed-status err" role="alert">${esc(b.error || "This folder could not be read.")}</div>` : ""}
      ${b.status === "ready" && !items.length ? `<div class="kk-ed-status">No folders in here.</div>` : ""}
      <div class="kk-ed-items">${items
        .map((i, n) => `<button class="it" data-fk="b-${n}" data-browse-in="${n}">${ic(iconName(i.icon), 20)}<span class="ks-ell" dir="auto">${esc(i.title)}</span>${ic("chevronRight", 20)}</button>`)
        .join("")}</div>
      ${b.total > (b.items || []).length ? `<button class="ks-btn line" data-fk="b-more" data-browse-more>Show more</button>` : ""}
      <button class="ks-btn line" data-fk="b-close" data-browse-close>Done</button></div>`;
  }

  _render() {
    if (!this._rows.buttons) this._syncRows(); // `hass` can arrive before `setConfig`
    const focused = this.shadowRoot.activeElement?.dataset?.fk;
    const eff = this._eff;
    const players = this._players();
    const current = this._config.entity || "";
    const options = [...new Set([...(current ? [current] : []), ...players])];
    const name = (id) => this._hass?.states?.[id]?.attributes?.friendly_name || id;
    const more = Object.keys(BUTTONS).filter((id) => !this._rows.buttons.some((r) => r.id === id));
    this.shadowRoot.innerHTML = `<div class="ks kk-ed">
      <label>Kodi player
        <select class="kk-ed-entity">${current ? "" : `<option value="">Choose a player</option>`}${options
          .map((id) => `<option value="${esc(id)}"${id === current ? " selected" : ""}>${esc(name(id))} (${esc(id)})</option>`)
          .join("")}</select></label>
      <label>Name (optional)<input class="kk-ed-name" type="text" value="${esc(this._config.name || "")}"></label>
      <div class="lab" id="kk-ed-show"><h3>Show</h3>
        <div class="chips" role="group" aria-labelledby="kk-ed-show">${SHOW.map(
          ([id, label]) => `<button class="ks-chip" data-fk="s-${id}" data-show="${id}" aria-pressed="${eff.show[id]}">${eff.show[id] ? ic("check", 18) : ""}${label}</button>`,
        ).join("")}</div></div>
      <div class="lab" id="kk-ed-layout"><h3>Layout on a phone</h3>
        <div class="ks-seg" role="group" aria-labelledby="kk-ed-layout">${LAYOUTS.map(
          ([id, label]) => `<button data-fk="l-${id}" data-layout="${id}" aria-pressed="${id === eff.layout}">${label}</button>`,
        ).join("")}</div></div>
      <div class="ks-note">A wide card (a tablet, an unfolded phone) shows now playing and the remote side by side in both layouts.</div>
      ${
        eff.layout === "faces"
          ? `<button class="kk-ed-sw" data-fk="a-1" role="switch" data-auto aria-checked="${eff.auto_switch}">Show Now by itself when something starts<i></i></button>
             <button class="kk-ed-sw" data-fk="a-2" role="switch" data-auto aria-checked="${eff.auto_switch}">Go back to the remote when it stops<i></i></button>`
          : `<div class="lab" id="kk-ed-idle"><h3>When nothing plays, the Now tab</h3>
              <div class="ks-seg" role="group" aria-labelledby="kk-ed-idle">${IDLE.map(
                ([id, label]) => `<button data-fk="i-${id}" data-idle="${id}" aria-pressed="${id === eff.idle_now}">${label}</button>`,
              ).join("")}</div></div>
            ${this._listHtml("tabs", "Tabs", "Drag or use the handle with the arrow keys to change the order. The eye hides a tab.")}`
      }
      <div class="lab" id="kk-ed-off"><h3>When the box is off</h3>
        <div class="ks-seg" role="group" aria-labelledby="kk-ed-off">${OFF.map(
          ([id, label]) => `<button data-fk="o-${id}" data-off="${id}" aria-pressed="${id === eff.when_off}">${label}</button>`,
        ).join("")}</div></div>
      ${this._listHtml("buttons", "Buttons", "The buttons of the remote, in order. The eye hides one.")}
      ${
        more.length
          ? `<div class="lab" id="kk-ed-more"><h3>More buttons</h3>
              <div class="chips" role="group" aria-labelledby="kk-ed-more">${more
                .map((id) => `<button class="ks-chip" data-fk="m-${id}" data-more="${id}">${ic("plus", 18)}${esc(BUTTONS[id].label)}</button>`)
                .join("")}</div></div>`
          : ""
      }
      ${this._pinsHtml()}
      <div class="kk-ed-live" role="status" aria-live="polite"></div></div>`;
    if (focused) this.shadowRoot.querySelector(`[data-fk="${CSS_escape(focused)}"]`)?.focus();
  }

  // ---------- events ----------

  _change(e) {
    if (e.target.matches(".kk-ed-entity")) this._set("entity", e.target.value);
    else if (e.target.matches(".kk-ed-name")) this._set("name", e.target.value.trim());
  }

  _click(e) {
    const t = e.target.closest("button");
    if (!t || t.disabled) return;
    const d = t.dataset;
    if (d.show) this._setShow(d.show, t.getAttribute("aria-pressed") !== "true");
    else if (d.layout) this._set("layout", d.layout === "faces" ? undefined : "tabs");
    else if (d.auto !== undefined) this._set("auto_switch", t.getAttribute("aria-checked") === "true" ? false : undefined);
    else if (d.off) this._set("when_off", d.off === "dim" ? undefined : "collapse");
    else if (d.idle) this._set("idle_now", d.idle === "show" ? undefined : "hide");
    else if (d.eye) {
      const key = t.closest("[data-list]").dataset.list;
      const row = this._rows[key].find((r) => r.id === d.eye);
      row.on = !row.on;
      this._writeList(key);
    } else if (d.more) {
      this._rows.buttons.push({ id: d.more, on: true });
      this._writeList("buttons");
    } else if (d.pinsRetry !== undefined) {
      this._pinsKey = "";
      this._loadPins();
    } else if (d.unpin) this._savePins((all) => all.filter((s) => s.id !== d.unpin));
    else if (d.browseOpen !== undefined) this._openBrowse();
    else if (d.browseClose !== undefined) this._closeBrowse("pin-open");
    else if (d.browseBack !== undefined) {
      if (this._browse.path == null) this._closeBrowse("pin-open");
      else this._loadFolder(this._browse.parent ?? null);
    } else if (d.browseIn !== undefined) {
      const item = this._browse.items.filter((i) => i.browsable)[Number(d.browseIn)];
      if (item) this._loadFolder(item.path, item.title);
    } else if (d.browseMore !== undefined) this._loadFolder(this._browse.path, this._browse.title, this._browse.items.length);
    else if (d.browsePin !== undefined) this._pinCurrent();
  }

  // ---------- reorder: keyboard (Space or Enter picks up, arrows move, Space or Enter drops, Escape cancels) and pointer ----------

  _announce(text) {
    const live = this.shadowRoot.querySelector(".kk-ed-live");
    if (live) live.textContent = text;
  }

  _order(ul) {
    return [...ul.children].map((li) => li.dataset.id);
  }

  _titleOf(li) {
    return li.querySelector(".t")?.textContent.trim() || li.dataset.id;
  }

  _keydown(e) {
    const handle = e.target.closest?.("[data-handle]");
    if (!handle) return;
    const li = handle.closest("li");
    const ul = li.parentElement;
    const g = this._grab;
    const title = this._titleOf(li);
    const total = ul.children.length;
    if (e.key === " " || e.key === "Enter") {
      e.preventDefault();
      if (!g) {
        this._grab = { ul, id: li.dataset.id, before: this._order(ul) };
        li.classList.add("is-held");
        handle.setAttribute("aria-pressed", "true");
        this._announce(`${title} picked up, position ${[...ul.children].indexOf(li) + 1} of ${total}. Use the arrow keys to move it, Space to drop, Escape to cancel.`);
      } else this._drop(true);
    } else if (g && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
      e.preventDefault();
      const prev = li.previousElementSibling;
      const next = li.nextElementSibling;
      if (e.key === "ArrowUp" && prev) ul.insertBefore(li, prev);
      else if (e.key === "ArrowDown" && next) ul.insertBefore(next, li);
      handle.focus();
      this._announce(`${title}, position ${[...ul.children].indexOf(li) + 1} of ${total}`);
    } else if (g && e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      this._drop(false);
    } else if (g && e.key === "Tab") this._drop(true);
  }

  _pointerdown(e) {
    const handle = e.target.closest?.("[data-handle]");
    if (!handle || e.button > 0 || this._grab) return;
    const li = handle.closest("li");
    const ul = li.parentElement;
    this._grab = { ul, id: li.dataset.id, before: this._order(ul), pointer: true };
    li.classList.add("is-held");
    e.preventDefault();
    const move = (ev) => {
      for (const other of [...ul.children]) {
        if (other === li) continue;
        const r = other.getBoundingClientRect();
        const before = [...ul.children].indexOf(other) < [...ul.children].indexOf(li);
        if (before && ev.clientY < r.top + r.height / 2) {
          ul.insertBefore(li, other);
          break;
        }
        if (!before && ev.clientY > r.top + r.height / 2) {
          ul.insertBefore(li, other.nextElementSibling);
        }
      }
    };
    const end = (ev) => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
      this._drop(ev.type === "pointerup");
    };
    // Moving the row in the DOM drops a pointer capture, so the drag listens on the window.
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
  }

  _drop(commit) {
    const g = this._grab;
    this._grab = null;
    if (!g) return;
    const order = this._order(g.ul);
    const kind = g.ul.dataset.list;
    if (!commit || same(order, g.before)) {
      this._announce(commit ? "Dropped, order unchanged" : "Cancelled, order restored");
      this._render();
      return;
    }
    const li = [...g.ul.children].find((x) => x.dataset.id === g.id);
    const title = this._titleOf(li);
    this._announce(`${title} dropped at position ${order.indexOf(g.id) + 1} of ${order.length}`);
    if (kind === "pins") {
      this._savePins((all) => {
        const known = new Map(all.map((s) => [s.id, s]));
        const head = order.filter((id) => known.has(id)).map((id) => known.get(id));
        return [...head, ...all.filter((s) => !order.includes(s.id))];
      });
    } else {
      this._rows[kind] = order.map((id) => this._rows[kind].find((r) => r.id === id));
      this._writeList(kind);
    }
    this.shadowRoot.querySelector(`[data-fk="h-${kind}-${CSS_escape(g.id)}"]`)?.focus();
  }

  // ---------- pinned folders (kodi/home/get and kodi/home/set; the layout has a revision) ----------

  _shown() {
    return (this._pins.layout?.shortcuts || []).filter((s) => s && typeof s.path === "string" && !s.path.startsWith("kodi://"));
  }

  _target() {
    return this._hass && this._config.entity ? targetOf(this._hass, this._config.entity) : null;
  }

  async _loadPins() {
    const target = this._target();
    const key = target ? target.device_id : "";
    if (!key || this._pinsKey === key) return;
    this._pinsKey = key;
    this._browse = null;
    this._pins = { state: "loading", layout: null, revision: 0, error: "" };
    this._render();
    const pins = this._pins;
    try {
      await this._reload(pins);
      if (this._pinsKey === key) pins.state = "ready";
    } catch (err) {
      if (this._pinsKey !== key) return;
      this._pins = { state: "failed", layout: null, revision: 0, error: "" };
    }
    if (this._pinsKey === key) this._render();
  }

  async _reload(pins = this._pins) {
    const answer = await call(this._hass, this._target(), "home/get");
    pins.layout = answer.layout;
    pins.revision = answer.revision;
  }

  /** Change the shortcuts with `edit(all)` and save; a revision conflict reloads the layout and retries once. */
  async _savePins(edit) {
    const pins = this._pins;
    const target = this._target();
    if (this._busy || !pins.layout) return;
    this._busy = true;
    pins.error = "";
    this._render();
    const attempt = () => {
      const shortcuts = edit(pins.layout.shortcuts || []);
      if (shortcuts.length > MAX_PINS) throw { message: `${MAX_PINS} pinned folders is the most.` };
      return call(this._hass, target, "home/set", { layout: { ...pins.layout, shortcuts }, revision: pins.revision });
    };
    try {
      let answer;
      try {
        answer = await attempt();
      } catch (err) {
        if (err?.code !== "conflict") throw err;
        await this._reload(pins);
        answer = await attempt();
      }
      pins.layout = answer.layout;
      pins.revision = answer.revision;
    } catch (err) {
      pins.error = err?.code === "conflict" ? "The pins were changed somewhere else. Try again." : err?.message || "The pins could not be saved.";
      try {
        await this._reload(pins);
      } catch {
        /* keep what is shown */
      }
    }
    this._busy = false;
    // The Kodi player changed while this was saving: the answer belongs to the old box.
    if (this._pins === pins) this._render();
  }

  _pinCurrent() {
    const b = this._browse;
    if (!b || b.path == null) return;
    const title = (b.title || b.path).slice(0, 80);
    this._savePins((all) => {
      if (all.some((s) => s.path === b.path)) return all;
      return [...all, { id: slug(title, new Set(all.map((s) => s.id))), title, path: b.path, icon: "mdi:folder" }];
    });
  }

  _openBrowse() {
    this._browse = { path: null, title: "", parent: null, items: [], total: 0, status: "loading" };
    this._render();
    this._loadFolder(null);
  }

  _closeBrowse(focus) {
    this._browse = null;
    this._render();
    if (focus) this.shadowRoot.querySelector(`[data-fk="${focus}"]`)?.focus();
  }

  async _loadFolder(path, title = "", start = 0) {
    const b = this._browse;
    if (!b) return;
    const keep = start ? b : { items: [] };
    this._browse = { ...b, path, title: title || (start ? b.title : ""), status: "loading", error: "", items: start ? keep.items : [] };
    this._render();
    const mine = this._browse;
    try {
      const answer = await call(this._hass, this._target(), "browse", { path, start, limit: 100 });
      if (this._browse !== mine) return;
      this._browse = {
        path,
        title: answer.title || title,
        parent: answer.parent ?? null,
        items: [...(start ? mine.items : []), ...(answer.items || [])],
        total: answer.total ?? 0,
        status: "ready",
      };
    } catch (err) {
      if (this._browse !== mine) return;
      this._browse = { ...mine, status: "failed", error: err?.message || "" };
    }
    this._render();
  }
}

const CSS_escape = (s) => String(s).replace(/["\\]/g, "\\$&");

if (!customElements.get("kodi-card-editor")) customElements.define("kodi-card-editor", KodiCardEditor);
