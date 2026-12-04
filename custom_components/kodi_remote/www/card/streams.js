// Audio and subtitle choice, the Tracks pane and the subtitle search sheet (DESIGN.md, Media card).
// Class prefix kc-streams-. `v` is the card's view object: { hass, target, state, send(action, value), tab(name) }.
import { ic } from "../shared/icons.js";
import { channelsName, codecName, esc, languageName } from "../shared/format.js";
import { loadSubtitle, searchSubtitles } from "../shared/api.js";

const flags = (s) => [s.forced && "forced", s.impaired && "SDH", s.external && "external"].filter(Boolean);

export function streamLabel(s, i = 0) {
  const lang = languageName(s.language) || s.name || `Track ${i + 1}`;
  return [lang, ...flags(s)].join(" · ");
}

const audioDetail = (s) => [codecName(s.codec), channelsName(s.channels)].filter(Boolean).join(" ");

/** The streams to show as one-tap buttons: the current one first, then the next ones in order. */
function pick(streams, currentIndex, max) {
  if (streams.length <= max) return streams;
  const at = Math.max(0, streams.findIndex((s) => s.index === currentIndex));
  return Array.from({ length: max }, (_, k) => streams[(at + k) % streams.length]);
}

export function renderAudioGroup(v) {
  const p = v.state.player;
  const streams = p.audio_streams || [];
  if (!streams.length) return "";
  const shown = pick(streams, p.current_audio, streams.length > 3 ? 2 : streams.length);
  const more = streams.length > 3;
  return `<div class="ks-grp kc-streams-audio"><div class="ks-gh"><b>Audio</b>${
    more ? `<button class="link" data-act="tab-tracks">${streams.length} tracks</button>` : `<span>${streams.length} ${streams.length === 1 ? "track" : "tracks"}</span>`
  }</div>
    <div class="ks-seg" style="--n:${shown.length + (more ? 1 : 0)}">${shown
      .map(
        (s) => `<button data-act="audio" data-index="${s.index}" aria-pressed="${p.current_audio === s.index}">
          <span dir="auto" class="ks-ell">${esc(streamLabel(s))}</span><small>${esc(audioDetail(s))}</small></button>`,
      )
      .join("")}${more ? `<button class="more" data-act="tab-tracks">All</button>` : ""}</div></div>`;
}

export function renderSubsGroup(v) {
  const p = v.state.player;
  const subs = p.subtitles || [];
  const on = p.subtitles_on;
  const shown = pick(subs, on ? p.current_subtitle : null, Math.min(2, subs.length));
  return `<div class="ks-grp kc-streams-subs"><div class="ks-gh"><b>Subtitles</b>${
    subs.length > 2 ? `<button class="link" data-act="tab-tracks">${subs.length} tracks</button>` : `<span>${subs.length} ${subs.length === 1 ? "track" : "tracks"}</span>`
  }</div>
    <div class="ks-seg" style="--n:${shown.length + 2}">
      <button data-act="subs-off" aria-pressed="${!on}">Off</button>${shown
        .map(
          (s) => `<button data-act="subtitle" data-index="${s.index}" aria-pressed="${!!on && p.current_subtitle === s.index}">
            <span dir="auto" class="ks-ell">${esc(languageName(s.language) || s.name || "Track")}</span>${
              flags(s).length ? `<small>${esc(flags(s).join(" · "))}</small>` : ""
            }</button>`,
        )
        .join("")}<button class="more" data-act="find-subs">${ic("magnify", 18)}Find</button></div></div>`;
}

export function renderTracks(v) {
  const p = v.state.player;
  const audio = p.audio_streams || [];
  const subs = p.subtitles || [];
  const row = (act, index, checked, title, detail) => `<button class="ks-li tap" role="radio" aria-checked="${checked}" data-act="${act}" ${index === null ? "" : `data-index="${index}"`}>
      <span class="${checked ? "" : "ks-sec"}">${ic(checked ? "radioboxMarked" : "radioboxBlank", 20)}</span>
      <span class="tx"><span dir="auto" class="ks-ell" style="display:block">${esc(title)}</span>${detail ? `<span class="ks-xs ks-sec">${esc(detail)}</span>` : ""}</span></button>`;
  return `<div class="ks-grp kc-streams-find"><div class="ks-gh"><b>Subtitles online</b></div>
      <button class="ks-btn tone" data-act="find-subs">${ic("download", 18)}Find subtitles online</button></div>
    <div class="ks-grp kc-streams-audio-list"><div class="ks-gh"><b>Audio</b><span>${audio.length} tracks</span></div>
      <div class="ks-list" role="radiogroup" aria-label="Audio">${
        audio.map((s, i) => row("audio", s.index, p.current_audio === s.index, streamLabel(s, i), audioDetail(s))).join("") ||
        `<span class="ks-note">No audio tracks</span>`
      }</div></div>
    <div class="ks-grp kc-streams-subs-list"><div class="ks-gh"><b>Subtitles</b><span>${subs.length} tracks</span></div>
      <div class="ks-list" role="radiogroup" aria-label="Subtitles">${row("subs-off", null, !p.subtitles_on, "Off", "")}${subs
        .map((s, i) => row("subtitle", s.index, !!p.subtitles_on && p.current_subtitle === s.index, streamLabel(s, i), ""))
        .join("")}</div></div>`;
}

/** Click handler for the audio and subtitle buttons; returns true when it handled the action. */
export function handleStreams(v, button) {
  const act = button.dataset.act;
  const index = button.dataset.index === undefined ? null : Number(button.dataset.index);
  if (act === "audio") v.send("audio_stream", index);
  else if (act === "subtitle") v.send("subtitle", index);
  else if (act === "subs-off") v.send("subtitles_on", false);
  else if (act === "tab-tracks") v.tab("tracks");
  else if (act === "find-subs") openSearch(v);
  else return false;
  return true;
}

// ---------- Subtitle search sheet ----------

// One sheet per card, keyed by the card's root element, so cards never share or close each other's sheet.
const sheets = new WeakMap();

const stars = (n) =>
  `<span class="ks-stars" aria-label="${n} of 5">${[1, 2, 3, 4, 5].map((k) => `<span class="${k <= n ? "on" : ""}">${ic(k <= n ? "star" : "starOutline", 14)}</span>`).join("")}</span>`;

const statusText = (a) =>
  ({ ok: `${a.count} found`, empty: "nothing found", timeout: "timed out", error: a.message || "failed" })[a.status] || a.status;

function renderSheet(sheet) {
  const m = sheet.model;
  const body = sheet.dialog.querySelector(".in");
  let html = "";
  if (m.loading === true) {
    html = `<div class="ks-skel"></div><div class="ks-skel"></div><div class="ks-skel"></div><div class="ks-note">${ic("magnify", 16)}Searching every subtitle add-on</div>`;
  } else if (m.error) {
    html = `<div class="ks-note error kc-streams-error">${ic("alertCircleOutline", 16)}<span>${esc(m.error)}</span></div>
      <button class="ks-btn line" data-act="retry-subs">Try again</button>`;
  } else {
    const langs = [...new Set(m.results.map((r) => r.language).filter(Boolean))];
    const shown = m.results.filter((r) => !m.filter || r.language === m.filter);
    html = `${
      langs.length > 1
        ? `<div class="kc-streams-chips" style="display:flex;gap:8px;overflow-x:auto;padding:6px 0">
          <button class="ks-chip" data-act="subs-filter" data-lang="" aria-pressed="${!m.filter}">All</button>${langs
            .map((l) => `<button class="ks-chip" data-act="subs-filter" data-lang="${esc(l)}" aria-pressed="${m.filter === l}">${esc(l)}</button>`)
            .join("")}</div>`
        : ""
    }
      <div class="ks-list kc-streams-results">${
        shown
          .map(
            (r) => `<button class="ks-li tap${m.loading === r.download ? " is-disabled" : ""}" data-act="subs-load" data-download="${esc(r.download)}" aria-label="Load ${esc(r.language)} from ${esc(r.addon_name)}">
          <span class="code">${esc((r.language_code || "?").toUpperCase())}</span>
          <span class="tx"><span dir="auto" class="ks-ell" style="display:block">${esc(r.label || r.language)}</span><span class="ks-xs ks-sec ks-ell" style="display:block">${esc(r.addon_name)}</span></span>
          ${stars(r.rating || 0)}<span class="act">${ic("download", 22)}</span></button>`,
          )
          .join("") || `<div class="ks-empty">No subtitles found</div>`
      }</div>
      <div class="ks-status kc-streams-status">${m.addons
        .map((a) => `<span>${ic(a.status === "ok" ? "check" : "alertCircleOutline", 14)}${esc(a.addon_name)}: ${esc(statusText(a))}</span>`)
        .join("")}</div>`;
  }
  if (m.loadError) html = `<div class="ks-note error">${ic("alertCircleOutline", 16)}<span>${esc(m.loadError)}</span></div>` + html;
  body.innerHTML = html;
}

async function runSearch(sheet) {
  const { v, model } = sheet;
  Object.assign(model, { loading: true, error: "", loadError: "", results: [], addons: [] });
  renderSheet(sheet);
  try {
    const answer = await searchSubtitles(v.hass, v.target);
    Object.assign(model, { loading: false, results: answer.results || [], addons: answer.addons || [] });
  } catch (err) {
    Object.assign(model, { loading: false, error: err?.message || "The search failed" });
  }
  if (sheet.dialog.open) renderSheet(sheet);
}

async function loadResult(sheet, download) {
  const { v, model } = sheet;
  model.loading = download;
  model.loadError = "";
  renderSheet(sheet);
  try {
    await loadSubtitle(v.hass, v.target, download);
    sheet.dialog.close();
  } catch (err) {
    model.loading = false;
    model.loadError = err?.message || "The subtitle could not be loaded";
    renderSheet(sheet);
  }
}

function createSheet(v) {
  const dialog = document.createElement("dialog");
  dialog.className = "ks-sheet bottom kc-streams-sheet";
  dialog.setAttribute("aria-label", "Find subtitles online");
  dialog.innerHTML = `<div style="display:flex;align-items:center;padding:8px 8px 0 24px">
      <b class="ks-l" style="flex:1">Find subtitles online</b>
      <button class="ks-ib" data-act="subs-close" aria-label="Close">${ic("close")}</button></div>
    <div class="in" style="padding-top:8px"></div>`;
  const sheet = { dialog, v, model: null };
  dialog.addEventListener("click", (event) => {
    const b = event.target.closest("[data-act]");
    if (!b) {
      if (event.target === dialog) dialog.close();
      return;
    }
    const act = b.dataset.act;
    if (act === "subs-close") dialog.close();
    else if (act === "retry-subs") runSearch(sheet);
    else if (act === "subs-filter") {
      sheet.model.filter = b.dataset.lang;
      renderSheet(sheet);
    } else if (act === "subs-load") loadResult(sheet, b.dataset.download);
  });
  v.root.append(dialog);
  return sheet;
}

export function openSearch(v) {
  let sheet = sheets.get(v.root);
  if (!sheet || !v.root.contains(sheet.dialog)) {
    sheet = createSheet(v);
    sheets.set(v.root, sheet);
  }
  sheet.model = { loading: true, error: "", loadError: "", results: [], addons: [], filter: "" };
  sheet.dialog.showModal();
  runSearch(sheet);
}

/** Close this card's sheet only. */
export function closeSearch(v) {
  const sheet = v?.root && sheets.get(v.root);
  if (sheet?.dialog.open) sheet.dialog.close();
}
