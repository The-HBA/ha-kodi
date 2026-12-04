// Keyboard prompt: the text box shown while Kodi asks for text (prefix kc-keyboard-).
// KodiState.keyboard is set (C2); the text goes to Kodi with the `send_text` control action (C1).
import { ic } from "../shared/icons.js";
import { esc } from "../shared/format.js";

/** Identity of the prompt: the card repaints the box only when this changes, so typing is never lost. */
export const keyboardKey = (keyboard) => (keyboard ? JSON.stringify([keyboard.title || "", keyboard.type || "keyboard"]) : "");

export function renderKeyboard(keyboard) {
  if (!keyboard) return "";
  const type = keyboard.type || "keyboard";
  const attrs = type === "password" ? ' type="password" autocomplete="off"' : type === "number" ? ' type="text" inputmode="numeric"' : ' type="text"';
  return `<div class="ks-grp is-ask kc-keyboard" role="group" aria-label="Kodi asks for text"><div class="ks-gh"><b>Kodi asks for text</b></div>
<div class="ks-sec ks-s kc-keyboard-title" dir="auto">${esc(keyboard.title || "Enter text")}</div>
<label class="ks-field"><input class="kc-keyboard-input"${attrs} ${type === "password" ? "" : ` value="${esc(keyboard.value || "")}"`} dir="auto" aria-label="Text for Kodi" enterkeyhint="send" autocapitalize="off"></label>
<div class="kc-keyboard-row"><button class="ks-btn line" data-kb="cancel">Cancel</button><button class="ks-btn fill" data-kb="send">${ic("send", 18)}Send to Kodi</button></div></div>`;
}

/** Cancel closes Kodi's keyboard with Back; Send (or Enter) sends the text and finishes the entry. */
export function bindKeyboard(root, getView) {
  const submit = async () => {
    const v = getView();
    const input = root.querySelector(".kc-keyboard-input");
    if (!v?.state?.keyboard || !input) return;
    const buttons = root.querySelectorAll("[data-kb]");
    buttons.forEach((b) => (b.disabled = true));
    try {
      await v.send("send_text", { text: input.value, done: true });
    } finally {
      buttons.forEach((b) => (b.disabled = false));
    }
  };
  root.addEventListener("click", (event) => {
    const button = event.target.closest("[data-kb]");
    if (!button) return;
    if (button.dataset.kb === "cancel") getView()?.send("back");
    else submit();
  });
  root.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && event.target.closest?.(".kc-keyboard-input") && !event.isComposing && event.keyCode !== 229) {
      event.preventDefault();
      submit();
    }
  });
}

// ---------- the keyboard sheet of the Kodi card ----------
// A bottom sheet over the page (Two faces and wide card; in the narrow Tabs layout the same content is the `is-ask`
// group above the panes): opens by itself when Kodi asks for text ("Kodi asks for text"), or from the Keyboard button ("Type on the TV"). Live sends the whole text with `done: false` after each change (250 ms pause).
const LIVE_PAUSE = 250;
let liveDefault = true;

export const KEYBOARD_CSS = `
dialog.kc-ksheet, .kc-kbd.is-ask { padding:var(--kr-s4); gap:var(--kr-s3); }
.kc-kbd.is-ask { display:flex; flex-direction:column; }
.kc-kbd.is-ask[hidden] { display:none; }
.kc-kbd .kc-ks-head { display:flex; align-items:baseline; justify-content:space-between; gap:var(--kr-s3); }
.kc-kbd .kc-ks-head b { font-size:var(--kr-t-l, 1.125rem); font-weight:var(--kr-w-medium); }
.kc-kbd .kc-ks-hint { color:var(--kr-text-2); font-size:var(--kr-t-s); }
.kc-kbd .ks-field input { text-align:start; }
.kc-kbd .kc-ks-tools { display:flex; align-items:center; justify-content:space-between; gap:var(--kr-s3); }
.kc-kbd .kc-ks-live { display:inline-flex; align-items:center; gap:var(--kr-s2); min-height:var(--kr-target); background:none; border:0; color:inherit; font:inherit; padding:0; }
.kc-kbd .kc-ks-track { width:40px; height:24px; border-radius:var(--kr-r-pill); background:var(--kr-line); position:relative; flex:none; }
.kc-kbd .kc-ks-track::after { content:""; position:absolute; top:3px; inset-inline-start:3px; width:18px; height:18px; border-radius:50%; background:var(--kr-card); border:1px solid var(--kr-text-2); box-sizing:border-box; }
.kc-kbd .kc-ks-live[aria-checked="true"] .kc-ks-track { background:var(--kr-accent); }
.kc-kbd .kc-ks-live[aria-checked="true"] .kc-ks-track::after { inset-inline-start:19px; border-color:var(--kr-accent); }
.kc-kbd .kc-ks-live:focus-visible { outline:2px solid var(--kr-accent); outline-offset:2px; }
.kc-kbd .kc-ks-live[hidden] { display:none; }
.kc-kbd .kc-ks-msg:empty { display:none; }
.kc-kbd .kc-ks-row { display:flex; gap:var(--kr-s2); justify-content:flex-end; }
.kc-kbd .kc-ks-row .fill { flex:1; }
`;

export class KeyboardSheet {
  /** `host`: an element inside the card's shadow root (the sheet); `groupHost`: where the Tabs layout shows the group. */
  constructor(host, groupHost, getView, onClose = () => {}) {
    this._getView = getView;
    this._onClose = onClose;
    this._mode = "";
    this._key = "";
    this._sent = "";
    const dialog = document.createElement("dialog");
    dialog.className = "ks-sheet bottom kc-ksheet kc-kbd";
    dialog.setAttribute("aria-labelledby", "kc-ks-title");
    host.append(dialog);
    const group = document.createElement("div");
    group.className = "ks-grp is-ask kc-kbd";
    group.setAttribute("role", "group");
    group.setAttribute("aria-labelledby", "kc-ks-title");
    group.hidden = true;
    groupHost.append(group);
    this._dialog = dialog;
    this._group = group;
    this._box = dialog;
    this._on = false;
    for (const box of [dialog, group]) {
      box.addEventListener("click", (event) => this._click(event));
      box.addEventListener("input", (event) => {
        if (!event.isComposing) this._typed();
      });
      box.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && event.target.closest?.(".kc-ks-input") && !event.isComposing && event.keyCode !== 229) {
          event.preventDefault();
          this._send();
        } else if (event.key === "Escape" && box === group) this._cancel();
      });
    }
    // Escape closes the sheet like Cancel.
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      this._cancel();
    });
  }

  get isOpen() {
    return this._on;
  }

  /**
   * Called on every repaint of the card. `asked`: Kodi's own prompt (KodiState.keyboard) or null; `local`: the Keyboard
   * button was pressed. Kodi's prompt wins; the sheet closes by itself when neither applies (Kodi closed its keyboard).
   */
  sync({ asked, local, focus = false, group = false }) {
    if (this._on && group !== (this._box === this._group)) {
      this._carry = this._input()?.value || "";
      this._close(false);
    }
    if (!asked) this._dismissed = "";
    if (asked) {
      // Cancel and Send close the sheet for this prompt; Kodi's state may still show it for a poll or two.
      const key = `asked|${keyboardKey(asked)}`;
      if (key === this._dismissed) return;
      if (!this._on || key !== this._key) this._open("asked", asked, key, group);
    } else if (local) {
      if (!this._on || this._mode !== "local") this._open("local", { title: "", type: "keyboard", value: "" }, "local", group);
      else if (focus) this._input()?.focus();
    } else if (this._on) this._close(false);
  }

  _input() {
    return this._box.querySelector(".kc-ks-input");
  }

  _open(mode, keyboard, key, group) {
    const type = keyboard.type || "keyboard";
    // Typed text carries over a resize (dialog to group) and a prompt of the same kind, never into or out of a password.
    const keep = this._carry || (this._on && this._type === type && type !== "password" ? this._input()?.value || "" : "");
    this._carry = "";
    const asked = mode === "asked";
    const attrs = type === "password" ? ' type="password" autocomplete="off"' : type === "number" ? ' type="text" inputmode="numeric"' : ' type="text"';
    const value = type === "password" ? "" : keep || keyboard.value || "";
    this._box = group ? this._group : this._dialog;
    this._mode = mode;
    this._key = key;
    this._type = type;
    this._sent = value;
    this._box.innerHTML = `<div class="kc-ks-head"><b id="kc-ks-title">${asked ? "Kodi asks for text" : "Type on the TV"}</b></div>
<div class="kc-ks-hint" dir="auto">${esc(asked ? keyboard.title || "Enter text" : "Goes to the text field selected on the TV")}</div>
<label class="ks-field"><input class="kc-ks-input"${attrs} value="${esc(value)}" dir="auto" aria-label="Text for Kodi" enterkeyhint="send" autocapitalize="off" spellcheck="false"></label>
<div class="kc-ks-tools"><button class="kc-ks-live" role="switch" aria-checked="${type !== "password" && liveDefault}" data-ks="live"${type === "password" ? " hidden" : ""}><span class="kc-ks-track" aria-hidden="true"></span>Live</button><button class="ks-btn line" data-ks="paste">${ic("contentPaste", 18)}Paste</button></div>
<div class="ks-note kc-ks-msg" role="status" aria-live="polite"></div>
<div class="kc-ks-row"><button class="ks-btn line" data-ks="cancel">Cancel</button><button class="ks-btn fill" data-ks="send">${ic("send", 18)}Send</button></div>`;
    if (!this._on) {
      if (group) this._group.hidden = false;
      else this._dialog.showModal();
    }
    this._on = true;
    this._input()?.focus();
  }

  _live() {
    return this._type !== "password" && this._box.querySelector("[data-ks=live]")?.getAttribute("aria-checked") === "true";
  }

  _say(text) {
    const el = this._box.querySelector(".kc-ks-msg");
    if (el) el.textContent = text;
  }

  _typed() {
    clearTimeout(this._timer);
    if (!this._live()) return;
    this._timer = setTimeout(() => this._pushLive(), LIVE_PAUSE);
  }

  _pushLive() {
    const text = this._input()?.value ?? "";
    if (text === this._sent) return;
    this._sent = text;
    this._getView()?.send("send_text", { text, done: false });
  }

  _click(event) {
    const button = event.target.closest("[data-ks]");
    if (!button) return;
    switch (button.dataset.ks) {
      case "live": {
        const on = button.getAttribute("aria-checked") !== "true";
        liveDefault = on;
        button.setAttribute("aria-checked", String(on));
        if (on) this._pushLive();
        break;
      }
      case "paste":
        this._paste();
        break;
      case "cancel":
        this._cancel();
        break;
      default:
        this._send();
    }
  }

  async _paste() {
    const input = this._input();
    if (!input) return;
    try {
      const text = await navigator.clipboard.readText();
      if (!text) throw new Error("empty");
      const from = input.selectionStart ?? input.value.length;
      const to = input.selectionEnd ?? from;
      input.setRangeText(text, from, to, "end");
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.focus();
    } catch {
      // The browser does not allow reading the clipboard here: the field's own paste (long press) does the job.
      input.focus();
      this._say("Press and hold in the field, then choose Paste.");
    }
  }

  // Cancel sends Back only when Kodi asked, so Kodi's keyboard closes.
  _cancel() {
    const asked = this._mode === "asked";
    this._close();
    if (asked) this._getView()?.send("back");
  }

  async _send() {
    const view = this._getView();
    const input = this._input();
    if (!view || !input) return;
    clearTimeout(this._timer);
    const key = this._key;
    const buttons = this._box.querySelectorAll("[data-ks]");
    buttons.forEach((b) => (b.disabled = true));
    try {
      // A failed send keeps the sheet open with the text, and says why.
      await (view.request ? view.request("send_text", { text: input.value, done: true }) : view.send("send_text", { text: input.value, done: true }));
    } catch (err) {
      buttons.forEach((b) => (b.disabled = false));
      view.toast?.(err);
      return;
    }
    buttons.forEach((b) => (b.disabled = false));
    if (this._key === key) this._close();
  }

  _close(byUser = true) {
    clearTimeout(this._timer);
    const was = this._on;
    if (was && byUser && this._mode === "asked") this._dismissed = this._key;
    this._mode = "";
    this._key = "";
    this._on = false;
    if (this._box === this._group) this._group.hidden = true;
    else if (this._dialog.open) this._dialog.close();
    this._box.replaceChildren();
    if (was && byUser) this._onClose();
  }
}
