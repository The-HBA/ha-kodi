// Live state of one Kodi box: the subscription and the client-side position clock (C1 `subscribe`).
import { subscribe } from "./api.js";

/** Position now, moved forward from the event by the speed; clamped to the duration. */
export function positionNow(player, now = Date.now()) {
  if (!player || !player.duration) return player?.position || 0;
  let position = player.position || 0;
  const speed = player.state === "playing" ? player.speed || 0 : 0;
  if (speed) {
    const at = Date.parse(player.updated_at);
    if (!Number.isNaN(at)) position += (speed * (now - at)) / 1000;
  }
  return Math.min(Math.max(position, 0), player.duration);
}

/** Keeps the latest KodiState and calls `onChange` for each event. Call `stop()` to end it. */
export class KodiFeed {
  constructor(hass, target, onChange) {
    this.state = null;
    this._stopped = false;
    this._unsub = null;
    subscribe(hass, target, (state) => {
      this.state = state;
      onChange(state);
    }).then(
      (unsub) => {
        if (this._stopped) unsub();
        else this._unsub = unsub;
      },
      () => onChange(null, true),
    );
  }

  stop() {
    this._stopped = true;
    this._unsub?.();
    this._unsub = null;
  }
}
