# Changelog

## Unreleased

- Fix: the card's editor failed with "this._rows.buttons is null" when Home Assistant handed it `hass` before the config (the YAML editor), so the card could not be added.
- New card option `when_off`: `dim` (default, the buttons stay, greyed out) or `collapse` (only the header stays while the box is off); in the editor under "When the box is off".

## 0.1.3-beta (2026-12-02)

The Kodi card (`kodi-card`): one card for the remote, the media view, search and the library, tied to one box through its entity. The earlier media card and remote card stay for now.

- Layouts for a phone (tabs), a tablet and a wide screen, with an editor for Show chips, layout, buttons (order and visibility), More buttons and tabs.
- Keyboard sheet: type or paste text for Kodi (for example a long SMB address) and send it live or with Send; Cancel closes Kodi's keyboard only when Kodi asked for it.
- Pin and Unpin a library folder from the card, and browse to a folder to pin it in the editor. Pins are stored on the Kodi box's entry in Home Assistant, not in the card's YAML.
- Add-on search lists only the add-ons whose root folder has a search entry and opens that entry's keyboard; an add-on that never asks for text gives a toast after 5 seconds.

## 0.1.2-beta (2026-12-02)

- Optional Wake-on-LAN: set the box's MAC address (and, across networks, a broadcast address) in the integration's options, and turning the player or the remote on sends a magic packet together with the usual `kodi.turn_on` trigger. Works only while the integration is loaded; a box that was off when Home Assistant started has no entity yet, so use Home Assistant's own `wake_on_lan.send_magic_packet` for that case.

## 0.1.1-beta (2026-12-02)

Fixes found on the first real install.

- Fix: pictures never showed (only the blue placeholder). Kodi's web server sends pictures without a Content-Type header and the proxy refused every one; it now names PNG, JPEG, GIF and WebP by their first bytes (never SVG).
- Fix: picture links are signed with Home Assistant's content user instead of the token of whichever client asked first. Links signed by another session (for example a service call from an automation or ha-mcp) were refused for everyone else, and Home Assistant banned the user's own phone and browser for the refusals.
- Brand icon is now Kodi's own logo mark (XBMC Foundation, trademark) instead of a generic remote shape.

## 0.1.0-beta (2026-12-02)

First pre-release. Replaces Home Assistant's built-in Kodi integration under the same domain `kodi`; an existing Kodi entry (and its media player entity, device, scripts and automations) carries over unchanged.

- Media player with Kodi's states, media browser (library, add-on folders, sources), media search and `kodi.call_method` with a response (administrators and automations only).
- Remote entity, audio track and subtitle selects, subtitle search through installed add-ons, sensors, buttons (library scans, reboot) and TV notifications.
- Media card and remote card (remote, search and library tabs), registered automatically.
- Works over Kodi's web server with a login; the websocket on port 9090 is optional (polling without it).

Known gaps: the sidebar dashboard is not built yet; the `kodi_keypress` event of the built-in integration is not ported.
