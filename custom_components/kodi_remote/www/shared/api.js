// The websocket helper of the cards: one place that knows the C1 command names (docs/contracts.md).

/** The target of every command: the device of the card's entity. */
export function targetOf(hass, entity) {
  const deviceId = hass?.entities?.[entity]?.device_id;
  return deviceId ? { device_id: deviceId } : null;
}

export const call = (hass, target, type, extra = {}) => hass.callWS({ type: `kodi_remote/${type}`, ...target, ...extra });

export const control = (hass, target, action, value) =>
  call(hass, target, "control", value === undefined ? { action } : { action, value });

export const searchSubtitles = (hass, target, extra = {}) => call(hass, target, "subtitles/search", extra);
export const loadSubtitle = (hass, target, download) => call(hass, target, "subtitles/load", { download });

/** Live KodiState; resolves to an unsubscribe function. */
export function subscribe(hass, target, callback) {
  return hass.connection.subscribeMessage((event) => callback(event.state), { type: "kodi_remote/subscribe", ...target });
}
