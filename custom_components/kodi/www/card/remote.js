// Remote tab: pinned-folder shortcuts, D-pad, keys and the volume row (prefix kc-remote-).
// Every button sends one C1 `control` action; arrows and volume repeat while held.
import { ic, ICONS } from "../shared/icons.js";
import { esc } from "../shared/format.js";

const REPEAT_DELAY = 450;
const REPEAT_EVERY = 110;
const REPEATING = new Set(["up", "down", "left", "right", "volume_up", "volume_down"]);
const ACTIONS = new Set([...REPEATING, "select", "back", "home", "info", "context_menu", "osd", "fullscreen", "mute"]);

const KEYS = [
  ["back", "arrowLeft", "Back"],
  ["home", "home", "Home"],
  ["context_menu", "menu", "Menu"],
  ["info", "informationOutline", "Info"],
  ["osd", "tune", "Player"],
  ["fullscreen", "fullscreen", "Full screen"],
];

/** "mdi:folder-star" -> "folderStar", or "folder" when the icon is not in the set. */
export function iconName(mdi) {
  const name = String(mdi || "").replace(/^mdi:/, "").replace(/-(\w)/g, (_, c) => c.toUpperCase());
  return ICONS[name] ? name : "folder";
}

/** The Kodi window that shows a shortcut's path (GUI.ActivateWindow). */
export function windowFor(path) {
  const p = String(path || "");
  return p.startsWith("musicdb://") || p.startsWith("library://music") || /^plugin:\/\/plugin\.(audio|music)\./.test(p) ? "music" : "videos";
}

export function renderShortcuts(shortcuts) {
  if (!shortcuts?.length) return "";
  return `<div class="ks-grp kc-remote-short"><div class="ks-gh"><b>Open on the TV</b><span>Pinned folders</span></div><div class="ks-short">${shortcuts
    .map(
      (s, i) =>
        `<button data-short="${i}">${ic(iconName(s.icon), 20)}<span class="ks-ell" dir="auto">${esc(s.title)}</span></button>`,
    )
    .join("")}</div></div>`;
}

const arrow = (cls, action, icon, label) =>
  `<button class="${cls}" data-key="${action}" aria-label="${label}">${ic(icon, 32)}</button>`;

export function renderPad() {
  return `<div class="ks-grp kc-remote-keys"><div class="ks-pad">${arrow("up", "up", "chevronUp", "Up")}${arrow("left", "left", "chevronLeft", "Left")}<button class="ok" data-key="select" aria-label="Select">OK</button>${arrow("right", "right", "chevronRight", "Right")}${arrow("down", "down", "chevronDown", "Down")}</div>
<div class="ks-keys">${KEYS.map(([action, icon, label]) => `<button data-key="${action}">${ic(icon, 20)}${label}</button>`).join("")}</div></div>`;
}

export function renderVolume(volume) {
  const level = Math.max(0, Math.min(100, Number(volume?.level) || 0));
  const muted = !!volume?.muted;
  return `<div class="ks-vol kc-remote-vol${muted ? " is-muted" : ""}"><button class="ks-ib" data-key="mute" aria-label="${muted ? "Unmute" : "Mute"}" aria-pressed="${muted}">${ic(muted ? "volumeOff" : "volumeHigh")}</button>
<button class="ks-ib" data-key="volume_down" aria-label="Volume down">${ic("volumeMinus")}</button>
<div class="sl" role="progressbar" aria-label="Volume" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${level}"><i style="width:${level}%"></i></div>
<span class="val">${muted ? "Muted" : `${level} %`}</span>
<button class="ks-ib" data-key="volume_up" aria-label="Volume up">${ic("volumePlus")}</button></div>`;
}

/** Update the volume row in place (bar, text, mute button) without replacing its buttons. */
export function paintVolume(root, volume) {
  const row = root.querySelector(".kc-remote-vol");
  if (!row) return;
  const level = Math.max(0, Math.min(100, Number(volume?.level) || 0));
  const muted = !!volume?.muted;
  row.classList.toggle("is-muted", muted);
  const mute = row.querySelector("[data-key=mute]");
  mute.setAttribute("aria-label", muted ? "Unmute" : "Mute");
  mute.setAttribute("aria-pressed", String(muted));
  const icon = ic(muted ? "volumeOff" : "volumeHigh");
  if (mute.innerHTML !== icon) mute.innerHTML = icon;
  const bar = row.querySelector(".sl");
  bar.setAttribute("aria-valuenow", String(level));
  bar.querySelector("i").style.width = `${level}%`;
  row.querySelector(".val").textContent = muted ? "Muted" : `${level} %`;
}

/**
 * One delegated listener set on the card root. `getView()` gives the card's view or null.
 * Returns `stop()`, which ends a running repeat (call it on disconnect and when Kodi goes off).
 */
export function bindRemote(root, getView) {
  let timer = null;
  const stop = () => {
    clearTimeout(timer);
    clearInterval(timer);
    timer = null;
  };
  const fire = (action) => {
    const v = getView();
    if (!v?.state || !ACTIONS.has(action)) return stop();
    v.send(action);
  };

  // Touch: nothing is sent on press (the finger may start a scroll); a tap sends on release, a hold (450 ms)
  // sends and repeats, a cancelled press (scroll) sends nothing. Mouse and pen send on press.
  let pending = null;
  // Listeners on the window live only while a key is held, so a removed card leaves none behind.
  const hidden = () => document.hidden && halt();
  function halt() {
    stop();
    pending = null;
    window.removeEventListener("blur", halt);
    document.removeEventListener("pointerup", halt);
    document.removeEventListener("visibilitychange", hidden);
  }
  const begin = (action) => {
    timer = setTimeout(() => {
      pending = null;
      fire(action);
      timer = setInterval(() => fire(action), REPEAT_EVERY);
    }, REPEAT_DELAY);
  };
  root.addEventListener("pointerdown", (event) => {
    const button = event.target.closest("[data-key]");
    if (!button || event.button > 0 || !REPEATING.has(button.dataset.key)) return;
    const action = button.dataset.key;
    stop();
    pending = null;
    try {
      button.setPointerCapture?.(event.pointerId);
    } catch {
      /* a pointer that is not active cannot be captured */
    }
    if (event.pointerType === "touch") pending = action;
    else fire(action);
    begin(action);
    window.addEventListener("blur", halt);
    document.addEventListener("pointerup", halt);
    document.addEventListener("visibilitychange", hidden);
  });
  root.addEventListener("pointerup", () => {
    const tap = pending;
    halt();
    if (tap) fire(tap);
  });
  for (const type of ["pointercancel", "lostpointercapture"]) root.addEventListener(type, halt);
  root.addEventListener("contextmenu", (event) => {
    if (event.target.closest("[data-key]")) event.preventDefault();
  });

  root.addEventListener("click", (event) => {
    const v = getView();
    if (!v?.state) return;
    const key = event.target.closest("[data-key]");
    if (key) {
      // A pointer press of a repeating key was sent on pointerdown; a keyboard press (detail 0) sends here.
      if (REPEATING.has(key.dataset.key) && event.detail !== 0) return;
      return fire(key.dataset.key);
    }
    const short = event.target.closest("[data-short]");
    const item = short && v.shortcuts?.[Number(short.dataset.short)];
    if (item) v.send("activate_window", { window: windowFor(item.path), parameters: [item.path] });
  });
  return halt;
}
