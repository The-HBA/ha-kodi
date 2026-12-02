# Changelog

## 0.1.0-beta (2026-12-02)

First pre-release. Replaces Home Assistant's built-in Kodi integration under the same domain `kodi`; an existing Kodi entry (and its media player entity, device, scripts and automations) carries over unchanged.

- Media player with Kodi's states, media browser (library, add-on folders, sources), media search and `kodi.call_method` with a response (administrators and automations only).
- Remote entity, audio track and subtitle selects, subtitle search through installed add-ons, sensors, buttons (library scans, reboot) and TV notifications.
- Media card and remote card (remote, search and library tabs), registered automatically.
- Works over Kodi's web server with a login; the websocket on port 9090 is optional (polling without it).

Known gaps: the sidebar dashboard is not built yet; the `kodi_keypress` event of the built-in integration is not ported.
