// Text helpers shared by the cards. No DOM, no Home Assistant objects.

export const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

/** 3725 -> "1:02:05", 65 -> "1:05". */
export function formatTime(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const ss = String(s).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

/** Wall-clock "HH:MM" of the moment `seconds` from now, in the given IANA time zone. */
export function formatEnds(seconds, timeZone, now = Date.now()) {
  try {
    return new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: timeZone || undefined }).format(
      new Date(now + seconds * 1000),
    );
  } catch {
    return "";
  }
}

const CODECS = {
  dtshd_ma: "DTS-HD MA", dtshd_hra: "DTS-HD HRA", dtshd: "DTS-HD", dts: "DTS", "dts-hd": "DTS-HD",
  truehd: "TrueHD", eac3: "Dolby Digital+", ac3: "Dolby Digital", aac: "AAC", flac: "FLAC", mp3: "MP3", opus: "Opus",
  vorbis: "Vorbis", pcm: "PCM", alac: "ALAC", hevc: "HEVC", h264: "H.264", av1: "AV1", vp9: "VP9",
};
export const codecName = (codec) => (codec ? CODECS[String(codec).toLowerCase()] || String(codec).toUpperCase() : "");

export function channelsName(n) {
  const map = { 1: "1.0", 2: "2.0", 3: "2.1", 4: "4.0", 5: "5.0", 6: "5.1", 7: "6.1", 8: "7.1" };
  return map[n] || (n ? String(n) : "");
}

const HDR = { dolbyvision: "Dolby Vision", hdr10: "HDR10", "hdr10+": "HDR10+", hdr10plus: "HDR10+", hlg: "HLG", hdr: "HDR" };
export const hdrName = (hdr) => (hdr ? HDR[String(hdr).toLowerCase()] || String(hdr) : "");

let names;
/** "ara" or "ar" -> "Arabic"; falls back to the code. */
export function languageName(code, locale = "en") {
  if (!code || code === "und") return "";
  try {
    names ||= new Intl.DisplayNames([locale], { type: "language" });
    const out = names.of(String(code).toLowerCase());
    if (out && out.toLowerCase() !== String(code).toLowerCase()) return out;
  } catch {
    /* fall through */
  }
  return String(code).toUpperCase();
}

/** "plugin.video.jellyfin" -> "Jellyfin"; "library" -> "Library". */
export function sourceName(source) {
  if (!source) return "";
  const last = String(source).split(".").pop();
  return last.charAt(0).toUpperCase() + last.slice(1);
}
