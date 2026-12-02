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
