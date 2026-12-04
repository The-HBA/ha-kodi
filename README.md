# Kodi Remote for Home Assistant

A Home Assistant integration for Kodi, with a media player card, a remote card and a sidebar dashboard: search, browse and control Kodi from your phone, tablet or laptop, including the folders of any Kodi add-on (Jellyfin, Plex, YouTube, ...).

> **Status: 0.2.0-beta.** The integration, the cards and the remote card work against a Kodi simulator and are being tried on a real box; the sidebar dashboard is not built yet. Install through HACS as a custom repository (`The-HBA/kodi-remote`, type Integration, tick pre-releases), then restart. The interfaces are in [docs/contracts.md](docs/contracts.md).

## What it does

- **Media player** with playing, paused, buffering, idle and off states, Home Assistant's media browser (library, add-on folders and sources) and media search.
- **Remote** entity with Kodi's navigation keys and any Kodi action.
- **Audio track and subtitle** selects, and subtitle search through whichever subtitle add-ons Kodi has installed.
- **Sensors** for what plays ("4K Dolby Vision HEVC 23.976", "DTS-HD MA 5.1 passthrough") and library counts; buttons for library scans and reboot; notifications on the TV.
- **`kodi_remote.call_method`** that returns Kodi's answer to the caller.
- **Cards and a sidebar dashboard** that every Home Assistant user can use, with a customisable home of library rows and pinned add-on folders.

Everything goes through Kodi itself (its web server, with your Kodi login). No media server address or API key is needed, so it works with whatever add-ons your Kodi uses. It runs beside Home Assistant's built-in Kodi integration under its own domain `kodi_remote`; the two never share an entry, a device or an entity. Add your Kodi box as a new "Kodi Remote" integration. Both integrations answer the same discovery, so ignore the built-in Kodi discovery card if you use this one.

## Coming from 0.1.x (domain `kodi`)

Versions up to 0.1.3-beta used the domain `kodi` and took over the built-in Kodi entry. From 0.2.0-beta the domain is `kodi_remote`, and this is a breaking change:

- Actions are `kodi_remote.<name>` (for example `kodi_remote.call_method`), and the event is `kodi_remote_call_method_result`.
- Entities live on the platform `kodi_remote`. Delete the old Kodi entry that 0.1.x used, remove the old download, install 0.2.0-beta, and add the box again. Scripts, automations and dashboards that name the old actions or entity ids need the new action names; the card names (`custom:kodi-card` and the others) did not change.
- Pinned folders were stored with the old entry and are not carried over.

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
