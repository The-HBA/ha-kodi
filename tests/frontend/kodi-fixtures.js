// KodiState builders for the card tests (docs/contracts.md, C2). Pictures are inline SVG, never a network call.
const art = (color) =>
  `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="200" height="300"><rect width="200" height="300" fill="${color}"/></svg>`)}`;

export const audio = [
  { index: 0, language: "eng", name: "English", codec: "dtshd_ma", channels: 6, default: true, forced: false, impaired: false, original: true, external: false },
  { index: 1, language: "ara", name: "Arabic", codec: "ac3", channels: 6, default: false, forced: false, impaired: false, original: false, external: false },
  { index: 2, language: "fra", name: "French", codec: "eac3", channels: 6, default: false, forced: false, impaired: false, original: false, external: false },
  { index: 3, language: "deu", name: "German", codec: "aac", channels: 2, default: false, forced: false, impaired: false, original: false, external: false },
];
const sub = (index, language, extra = {}) => ({ index, language, name: language, codec: null, channels: null, default: false, forced: false, impaired: false, original: false, external: false, ...extra });
export const subtitles = [sub(0, "eng"), sub(1, "eng", { impaired: true }), sub(2, "ara"), sub(3, "fra", { forced: true })];

export function item(extra = {}) {
  return {
    kind: "movie", id: 327, title: "The Odyssey", subtitle: "2026", year: 2026, runtime: 10800, rating: 7.9,
    art: { poster: art("#556"), fanart: null, thumb: null, clearlogo: null },
    resume: null, watched: false, playable: true, browsable: false, path: null, file: null, source: "plugin.video.jellyfin",
    show: null, season: null, episode: null, artist: null, album: null, ...extra,
  };
}

export function kodiState(kind = "playing", extra = {}) {
  const base = {
    available: true, connection: "polling", window: { id: 12005, name: "fullscreenvideo" }, keyboard: null,
    volume: { level: 80, muted: false }, updated_at: new Date().toISOString(),
  };
  if (kind === "off") {
    return { ...base, available: false, connection: "offline", window: null, volume: { level: 0, muted: false }, player: { state: "off", player: null, item: null, position: 0, duration: 0, speed: 0, audio_streams: [], subtitles: [], tech: null } };
  }
  if (kind === "idle") {
    return { ...base, player: { state: "idle", player: null, item: null, position: 0, duration: 0, speed: 0, audio_streams: [], subtitles: [], tech: null }, ...extra };
  }
  return {
    ...base,
    player: {
      state: kind, player: { id: 1, type: "video" }, item: item(), position: 1840, duration: 10800, speed: kind === "paused" ? 0 : 1,
      updated_at: new Date().toISOString(), can_seek: true,
      audio_streams: audio, current_audio: 0, subtitles, current_subtitle: 2, subtitles_on: true, audio_delay: 0, view_mode: "normal",
      repeat: "off", shuffle: false, queue_position: 0, queue_length: 1,
      tech: { resolution: "4K", hdr: "dolbyvision", video_codec: "hevc", video_decoder: "am-h265", fps: 23.976, audio_codec: "dtshd_ma", channels: 6, passthrough: true, screen: "3840x2160 @ 23.98 Hz" },
      ...extra,
    },
  };
}

export const searchAnswer = {
  results: [
    { addon: "service.subtitles.opensubtitles-com", addon_name: "OpenSubtitles.com", language: "Arabic", language_code: "ar", rating: 5, label: "Arabic", download: "plugin://service.subtitles.opensubtitles-com/?action=download&id=1&language=ar" },
    { addon: "service.subtitles.opensubtitles-com", addon_name: "OpenSubtitles.com", language: "English", language_code: "en", rating: 4, label: "English", download: "plugin://service.subtitles.opensubtitles-com/?action=download&id=2&language=en" },
    { addon: "service.subtitles.subsceneplus", addon_name: "Subscene+", language: "English", language_code: "en", rating: 2, label: "English", download: "plugin://service.subtitles.subsceneplus/?action=download&id=3" },
  ],
  addons: [
    { addon: "service.subtitles.opensubtitles-com", addon_name: "OpenSubtitles.com", status: "ok", count: 2, elapsed_ms: 1040 },
    { addon: "service.subtitles.subsceneplus", addon_name: "Subscene+", status: "ok", count: 1, elapsed_ms: 2210 },
    { addon: "service.subtitles.opensubtitles", addon_name: "OpenSubtitles.org", status: "timeout", count: 0, elapsed_ms: 15000 },
  ],
};
