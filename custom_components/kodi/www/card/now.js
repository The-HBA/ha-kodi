// "Playing" pane of the media card: now playing, progress, transport, volume (DESIGN.md, Media card).
// Class prefix kc-now-. `v` is the card's view object: { hass, state, send(action, value), tz }.
import { ic } from "../shared/icons.js";
import { channelsName, codecName, esc, formatEnds, formatTime, hdrName } from "../shared/format.js";
import { positionNow } from "../shared/state.js";

const badgesOf = (tech) => {
  if (!tech) return [];
  const audio = [codecName(tech.audio_codec), channelsName(tech.channels)].filter(Boolean).join(" ");
  return [tech.resolution, hdrName(tech.hdr), audio].filter(Boolean);
};

export function renderNow(v) {
  const { player, volume } = v.state;
  const item = player.item;
  const playing = player.state === "playing" || player.state === "buffering";
  const parts = [];
  if (!item || player.state === "idle") {
    parts.push(`<div class="ks-empty kc-now-idle">${ic("television", 32)}<span>Nothing is playing</span></div>`);
  } else {
    const art = item.art?.poster || item.art?.thumb;
    const sub = item.subtitle && item.subtitle !== item.title ? item.subtitle : "";
    parts.push(`<div class="ks-now kc-now-item">
      ${art ? `<img src="${esc(art)}" alt="" loading="lazy">` : `<img alt="" class="kc-now-noart">`}
      <div class="t">
        <b dir="auto" class="kc-now-title">${esc(item.title)}</b>
        ${sub ? `<span dir="auto" class="ks-sec ks-s kc-now-sub">${esc(sub)}</span>` : ""}
        <div class="ks-badges kc-now-tech">${badgesOf(player.tech)
          .map((b) => `<span class="ks-badge">${esc(b)}</span>`)
          .join("")}</div>
      </div></div>`);
    parts.push(`<div class="ks-prog kc-now-prog${player.state === "buffering" ? " is-buffering" : ""}">
      <div class="trk kc-now-trk" role="slider" tabindex="0" aria-label="Position" aria-valuemin="0" aria-valuemax="${Math.round(player.duration || 0)}"><i></i><em></em></div>
      <div class="tm"><span class="kc-now-pos" dir="ltr"></span><span class="kc-now-rem" dir="ltr"></span></div></div>`);
    parts.push(`<div class="ks-tr kc-now-tr">
      <button class="ks-ib" data-act="previous" aria-label="Previous">${ic("skipPrevious")}</button>
      <button class="ks-ib" data-act="back10" aria-label="Back 10 seconds">${ic("rewind10")}</button>
      <button class="ks-play" data-act="play_pause" aria-label="${playing ? "Pause" : "Play"}">${ic(playing ? "pause" : "play", 32)}</button>
      <button class="ks-ib" data-act="fwd30" aria-label="Forward 30 seconds">${ic("fastForward30")}</button>
      <button class="ks-ib" data-act="next" aria-label="Next">${ic("skipNext")}</button>
      <button class="ks-ib dim" data-act="stop" aria-label="Stop">${ic("stop")}</button></div>`);
  }
  const muted = volume?.muted;
  parts.push(`<div class="ks-vol kc-now-vol${muted ? " is-muted" : ""}">
    <button class="ks-ib" data-act="mute" aria-label="${muted ? "Unmute" : "Mute"}">${ic(muted ? "volumeOff" : "volumeHigh")}</button>
    <button class="ks-ib" data-act="volume_down" aria-label="Volume down">${ic("volumeMinus")}</button>
    <div class="sl kc-now-sl" role="slider" tabindex="0" aria-label="Volume" aria-valuemin="0" aria-valuemax="100"><i></i></div>
    <button class="ks-ib" data-act="volume_up" aria-label="Volume up">${ic("volumePlus")}</button>
    <span class="val kc-now-val"></span></div>`);
  return parts.join("");
}

/** Update the moving parts without a re-render (called twice a second and after each render). */
export function tickNow(root, v) {
  const state = v.state;
  if (!state) return;
  const player = state.player;
  const prog = root.querySelector(".kc-now-trk");
  if (prog && !prog.dataset.drag) {
    const dur = player.duration || 0;
    const pos = positionNow(player, v.elapsed);
    paintProgress(root, pos, dur, player, v.tz);
  }
  const vol = root.querySelector(".kc-now-sl");
  if (vol && !vol.dataset.drag) paintVolume(root, state.volume);
}

function paintProgress(root, pos, dur, player, tz) {
  const pct = dur ? (pos / dur) * 100 : 0;
  const trk = root.querySelector(".kc-now-trk");
  trk.querySelector("i").style.width = `${pct}%`;
  trk.querySelector("em").style.left = `${pct}%`;
  trk.setAttribute("aria-valuenow", String(Math.round(pos)));
  root.querySelector(".kc-now-pos").textContent = formatTime(pos);
  const left = Math.max(0, dur - pos);
  const speed = player.state === "playing" ? player.speed || 1 : 0;
  const ends = dur && speed > 0 && !root.dataset.noEnds ? ` · ends ${formatEnds(left / speed, tz)}` : "";
  root.querySelector(".kc-now-rem").textContent = dur ? `-${formatTime(left)}${ends}` : "";
}

function paintVolume(root, volume) {
  const level = volume?.level ?? 0;
  const sl = root.querySelector(".kc-now-sl");
  sl.querySelector("i").style.width = `${level}%`;
  sl.setAttribute("aria-valuenow", String(level));
  root.querySelector(".kc-now-val").textContent = volume?.muted ? "Muted" : `${level} %`;
}

const fraction = (event, el) => {
  const r = el.getBoundingClientRect();
  return Math.min(1, Math.max(0, (event.clientX - r.left) / r.width));
};

/** One delegated listener set on the card root: transport buttons, seek bar and volume bar. */
export function bindNow(root, getView, onIdle) {
  root.addEventListener("click", (event) => {
    const button = event.target.closest("[data-act]");
    const v = getView();
    if (!button || !v?.state) return;
    const act = button.dataset.act;
    if (act === "back10") v.send("seek", { seconds: -10 });
    else if (act === "fwd30") v.send("seek", { seconds: 30 });
    else if (["play_pause", "stop", "next", "previous", "volume_up", "volume_down"].includes(act)) v.send(act);
    else if (act === "mute") v.send("mute");
  });

  const dragBar = (selector, move, commit) => {
    root.addEventListener("pointerdown", (event) => {
      const bar = event.target.closest(selector);
      if (!bar || !getView()?.state) return;
      bar.dataset.drag = "1";
      bar.setPointerCapture?.(event.pointerId);
      move(event, bar);
      const onMove = (e) => move(e, bar);
      const done = (e) => {
        bar.removeEventListener("pointermove", onMove);
        bar.removeEventListener("pointerup", done);
        bar.removeEventListener("pointercancel", cancel);
        commit(e, bar);
        delete bar.dataset.drag;
        onIdle();
      };
      const cancel = () => {
        bar.removeEventListener("pointermove", onMove);
        bar.removeEventListener("pointerup", done);
        bar.removeEventListener("pointercancel", cancel);
        delete bar.dataset.drag;
        onIdle();
      };
      bar.addEventListener("pointermove", onMove);
      bar.addEventListener("pointerup", done);
      bar.addEventListener("pointercancel", cancel);
    });
  };

  dragBar(
    ".kc-now-trk",
    (event, bar) => {
      const v = getView();
      if (!v.state.player.can_seek) return;
      const dur = v.state.player.duration || 0;
      paintProgress(root, fraction(event, bar) * dur, dur, v.state.player, v.tz);
    },
    (event, bar) => {
      const v = getView();
      if (v.state.player.can_seek) v.send("seek", { position: Math.round(fraction(event, bar) * (v.state.player.duration || 0)) });
    },
  );
  dragBar(
    ".kc-now-sl",
    (event, bar) => paintVolume(root, { level: Math.round(fraction(event, bar) * 100), muted: false }),
    (event, bar) => getView().send("volume_set", Math.round(fraction(event, bar) * 100)),
  );

  root.addEventListener("keydown", (event) => {
    const v = getView();
    if (!v?.state) return;
    const bar = event.target.closest?.(".kc-now-trk, .kc-now-sl");
    if (!bar || !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
    event.preventDefault();
    const up = event.key === "ArrowRight" || event.key === "ArrowUp";
    if (bar.classList.contains("kc-now-sl")) v.send(up ? "volume_up" : "volume_down");
    else if (v.state.player.can_seek) v.send("seek", { seconds: up ? 30 : -10 });
  });
}
