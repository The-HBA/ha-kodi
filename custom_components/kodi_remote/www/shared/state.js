// Live state of one Kodi box: the subscription and the client-side position clock (C1 `subscribe`).
import { subscribe } from "./api.js";

/**
 * Position now: the event's position moved forward by the speed for the time since the event
 * ARRIVED here (`elapsedMs`). The server's `updated_at` is never compared with this browser's
 * clock, so a skewed clock on either side changes nothing.
 */
export function positionNow(player, elapsedMs = 0) {
  if (!player || !player.duration) return player?.position || 0;
  const speed = player.state === "playing" ? player.speed || 0 : 0;
  const position = (player.position || 0) + (speed * Math.max(0, elapsedMs)) / 1000;
  return Math.min(Math.max(position, 0), player.duration);
}

/** Keeps the latest KodiState and calls `onChange` for each event. Call `stop()` to end it. */
export class KodiFeed {
  constructor(hass, target, onChange) {
    this.state = null;
    this._stopped = false;
    this._unsub = null;
    this.arrivedAt = performance.now();
    subscribe(hass, target, (state) => {
      if (this._stopped) return;
      this.state = state;
      this.arrivedAt = performance.now();
      onChange(state);
    }).then(
      (unsub) => {
        if (this._stopped) unsub();
        else this._unsub = unsub;
      },
      () => onChange(null, true),
    );
  }

  /** Milliseconds since the latest event arrived (monotonic clock). */
  get elapsed() {
    return performance.now() - this.arrivedAt;
  }

  stop() {
    this._stopped = true;
    this._unsub?.();
    this._unsub = null;
  }
}
