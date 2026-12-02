# Kodi for Home Assistant

A Home Assistant integration for Kodi, with a media player card, a remote card and a sidebar dashboard: search, browse and control Kodi from your phone, tablet or laptop, including the folders of any Kodi add-on (Jellyfin, Plex, YouTube, ...).

> **Status: 0.1.3-beta.** The integration, the media card and the remote card work against a Kodi simulator and are being tried on a real box; the sidebar dashboard is not built yet. Install through HACS as a custom repository (`The-HBA/ha-kodi`, type Integration, tick pre-releases), then restart. The interfaces are in [docs/contracts.md](docs/contracts.md).

## What it does

- **Media player** with playing, paused, buffering, idle and off states, Home Assistant's media browser (library, add-on folders and sources) and media search.
- **Remote** entity with Kodi's navigation keys and any Kodi action.
- **Audio track and subtitle** selects, and subtitle search through whichever subtitle add-ons Kodi has installed.
- **Sensors** for what plays ("4K Dolby Vision HEVC 23.976", "DTS-HD MA 5.1 passthrough") and library counts; buttons for library scans and reboot; notifications on the TV.
- **`kodi.call_method`** that returns Kodi's answer to the caller.
- **Cards and a sidebar dashboard** that every Home Assistant user can use, with a customisable home of library rows and pinned add-on folders.

Everything goes through Kodi itself (its web server, with your Kodi login). No media server address or API key is needed, so it works with whatever add-ons your Kodi uses. It replaces Home Assistant's built-in Kodi integration (same domain `kodi`): an existing Kodi entry, its media player entity, device and automations carry over unchanged; install through HACS and restart.

## Requirements

- Home Assistant 2026.9 or newer.
- Kodi 19 or newer (JSON-RPC 13+) with "Allow remote control via HTTP" on and a user name and password set (Settings, Services, Control).
- Optional: "Allow remote control from applications on other systems" for instant updates over Kodi's port 9090; without it the integration polls.

## Development

```bash
# Lint and the Python tests (Linux: the Home Assistant test harness needs it)
pip install -r requirements_test.txt
ruff check . && ruff format --check . && python -m pytest -q

# Browser tests of the cards against a fake Home Assistant
cd tests/frontend && npm ci && npx playwright install chromium && npx playwright test
```

## License

MIT, see [LICENSE](LICENSE). Kodi is a trademark of the XBMC Foundation; this project is not affiliated with it.
