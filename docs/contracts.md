# Contracts

The fixed interfaces between the parts of Kodi: the Home Assistant integration (`custom_components/kodi_remote/`), its Kodi client (`lib/`), the cards and the sidebar dashboard (`www/`), and the test tools (`tools/`). Code on either side of an interface follows this file; a change to it is made here first.

Contract version **2** (version 1 locked 2026-12-01; version 2 locked 2026-12-04 by the rename to `kodi_remote`: the domain, actions, events, websocket commands, static path and picture proxy carry the domain name; see `CHANGELOG.md`). Adding a field, a command, an action or an error code is a minor change and keeps old clients working. Renaming or removing anything, or changing a type, is a breaking change: it needs a new contract version and a note in `CHANGELOG.md`.

| Contract | Covers |
|---|---|
| [C1](#c1-websocket-commands) | Websocket commands used by the cards and the dashboard |
| [C2](#c2-data-shapes) | JSON shapes: `MediaItem`, `MediaRef`, `PlayerState`, `Stream`, `KodiState`, `SettingInfo`, `HomeLayout` |
| [C3](#c3-fixtures) | Recorded Kodi answers and the simulator built from them |
| [C4](#c4-front-end-files) | Front-end files, element names, CSS prefixes, URLs |
| [C5](#c5-entities-services-and-configuration) | Device, entities, actions (services), events, configuration |
| [Errors](#errors) | Error codes shared by C1 and C5 |

Words used here:
- **Kodi path**: any string Kodi's `Files.GetDirectory` accepts: `videodb://`, `musicdb://`, `library://`, `plugin://` (any add-on), `addons://`, `sources://`, `special://` and folders inside a configured source.
- **Library item**: a movie, show, season, episode, music video, artist, album or song in Kodi's own database (this includes everything Jellyfin for Kodi or another sync add-on writes there). It has a numeric database id.
- **Add-on item**: an entry inside a `plugin://` folder. It has no database id; it plays through its own `file`.
- Times are seconds (floats allowed). Timestamps are ISO 8601 with time zone. Text from Kodi is passed through as Kodi sends it, with Kodi's formatting tags (`[B]`, `[COLOR ...]`, ...) removed.

## C1 Websocket commands

The cards and the dashboard talk to the integration over Home Assistant's websocket (`hass.callWS` and `hass.connection.subscribeMessage`). Every command type starts with `kodi_remote/`.

**Target.** Every command except `kodi_remote/entries` names one Kodi box by `entry_id` (config entry id) or `device_id` (Home Assistant device id); exactly one of the two. An unknown id, or a box whose entry is not loaded, answers `not_found`.

**Access.** "user" means every logged-in Home Assistant user. "admin" means a Home Assistant administrator; the entry option `open_admin` (C5) opens these commands to every user, except `kodi_remote/raw`, which always needs an administrator. A refused command answers `unauthorized`. The same rule covers the `kodi_remote.call_method` action (C5), which can run any Kodi method. "user" commands are meant for a household remote: anyone who may use Home Assistant may control playback, browse Kodi's library, add-ons and sources, and open Kodi windows. Paths on the box's own file system (`special://`, `/...`) are browsed by administrators only.

**Answers.** A successful command answers the JSON object shown. A failed command answers Home Assistant's standard error message with one of the codes in [Errors](#errors) and a readable `message`.

**Timeouts.** One Kodi call: 10 s. A `plugin://` folder: 30 s (add-ons ask their own server; Jellyfin takes about 1 to 1.5 s per level). Subtitle add-ons: 15 s each by default. A call past its limit answers `timeout`.

### Summary

| Command | Access | Purpose | Main Kodi calls |
|---|---|---|---|
| `kodi_remote/entries` | user | List the Kodi boxes and what this user may do | none (cached) |
| `kodi_remote/subscribe` | user | Live `KodiState` of one box | `Player.*`, `Application.GetProperties`, `GUI.GetProperties`, `XBMC.GetInfoLabels`, `XBMC.GetInfoBooleans` |
| `kodi_remote/search` | user | Search the library | `VideoLibrary.Get*`, `AudioLibrary.Get*` with a title filter, one batch |
| `kodi_remote/browse` | user | List a folder (library, add-on, source, our own lists) | `Files.GetDirectory`, `Addons.GetAddons`, `Files.GetSources`, `VideoLibrary.Get*` |
| `kodi_remote/item` | user | Details of one item | `VideoLibrary.Get*Details`, `AudioLibrary.Get*Details`, `Files.GetFileDetails` |
| `kodi_remote/play` | user | Play now, next or at the end of the queue | `Player.Open`, `Playlist.Insert`, `Playlist.Add` |
| `kodi_remote/control` | user | Navigation, transport, volume, streams, queue edits | `Input.*`, `Player.*`, `Application.*`, `Playlist.*`, `GUI.ActivateWindow` |
| `kodi_remote/queue` | user | The current play queue | `Playlist.GetItems` |
| `kodi_remote/watched` | user | Mark a library item watched or not watched | `VideoLibrary.Set*Details` |
| `kodi_remote/subtitles/search` | user | Search every installed subtitle add-on for the playing video | `Addons.GetAddons`, `Files.GetDirectory` |
| `kodi_remote/subtitles/load` | user | Download one result and switch to it | `Files.GetDirectory`, `Player.AddSubtitle` |
| `kodi_remote/home/get` | user | Dashboard home layout and card shortcuts | none (Home Assistant storage) |
| `kodi_remote/home/set` | user | Save the layout | none (Home Assistant storage) |
| `kodi_remote/settings/get` | admin | Kodi settings with labels and help | `Settings.GetSections`, `Settings.GetCategories`, `Settings.GetSettings` |
| `kodi_remote/settings/set` | admin | Change one setting, read back | `Settings.SetSettingValue`, `Settings.GetSettingValue` |
| `kodi_remote/settings/reset` | admin | Reset one setting to its default | `Settings.ResetSettingValue` |
| `kodi_remote/addons/list` | admin | Installed add-ons | `Addons.GetAddons` |
| `kodi_remote/addons/execute` | admin | Run an add-on | `Addons.ExecuteAddon` |
| `kodi_remote/addons/enable` | admin | Enable or disable an add-on | `Addons.SetAddonEnabled` |
| `kodi_remote/system` | admin | Power and library maintenance | `System.*`, `Application.Quit`, `VideoLibrary.Scan`/`Clean`, `AudioLibrary.Scan`/`Clean` |
| `kodi_remote/backup/list` | admin | CoreELEC backups and the Backup add-on | `Files.GetDirectory`, `Addons.GetAddonDetails` |
| `kodi_remote/backup/run` | admin | Start a backup through the Backup add-on | `Addons.ExecuteAddon` |
| `kodi_remote/raw` | admin only | Any JSON-RPC call | the given method |

### `kodi_remote/entries`

No target. Lists every loaded Kodi entry (every user sees every entry).

```json
{"type": "kodi_remote/entries"}
```

```json
{
  "entries": [
    {
      "entry_id": "01K...",
      "device_id": "a1b2...",
      "title": "Living room Kodi",
      "available": true,
      "connection": "polling",
      "version": {"kodi": "21.2", "jsonrpc": "13.5"},
      "entities": {"player": "media_player.living_room_kodi", "remote": "remote.living_room_kodi"},
      "admin": false,
      "panel": true
    }
  ]
}
```

- `connection`: `websocket` (push on Kodi's port 9090), `polling` (HTTP only) or `offline`.
- `entities`: entity ids by `translation_key` (C5), only for enabled entities.
- `admin`: this user may use the admin commands (an administrator, or the entry has `open_admin`). `kodi_remote/raw` still needs `is_admin`.
- `panel`: the sidebar dashboard is on for this entry (option `show_panel`).
- No host, port, user name or password ever appears in any answer.

### `kodi_remote/subscribe`

Live state. Sends one event at once and one after every change; ends when the frontend unsubscribes. While at least one subscription is open, polling runs at the fast interval (C5 option `scan_interval_active`).

```json
{"type": "kodi_remote/subscribe", "entry_id": "01K..."}
```

Event:

```json
{"state": {"available": true, "connection": "polling", "player": {"...": "PlayerState"}, "window": {"id": 12005, "name": "fullscreenvideo"}, "keyboard": null, "volume": {"level": 80, "muted": false}, "updated_at": "2026-12-01T21:04:05+03:00"}}
```

- `state` is a full `KodiState` (C2) every time, never a diff.
- Renamed from the draft in the project plan: `PlayerState.kind` is `player.type`, `tech.frame_rate` is `tech.fps`.
- The position is not sent every second. The client moves it forward itself from `player.position`, `player.speed` and `player.updated_at`. A new event comes when anything else changes, after a seek, or when Kodi's position is more than 2 s off the expected one.
- `keyboard` is not null while Kodi shows its on-screen keyboard (for example an add-on's own search). The card then shows a text box and sends the text with `control` action `send_text`. This is how searching inside any add-on works (Jellyfin, Plex, YouTube, ...).
- When Kodi cannot be reached, events keep coming with `available: false`, `connection: "offline"` and `player.state: "off"`.

### `kodi_remote/search`

Searches Kodi's database (every library item, whichever add-on synced it) by title, all kinds in one Kodi batch call.

| Field | Type | Default | Rule |
|---|---|---|---|
| `query` | string | required | 1 to 100 characters after trimming |
| `kinds` | list | all | subset of `movie`, `tvshow`, `episode`, `musicvideo`, `artist`, `album`, `song` |
| `limit` | int | 20 | per kind, 1 to 100 |

```json
{"type": "kodi_remote/search", "entry_id": "01K...", "query": "odyssey", "kinds": ["movie", "tvshow"]}
```

```json
{
  "query": "odyssey",
  "results": {"movie": [{"...": "MediaItem"}], "tvshow": []},
  "totals": {"movie": 2, "tvshow": 0}
}
```

- Match: Kodi filter operator `contains`, case-insensitive, on these fields: `movie`, `tvshow`, `musicvideo`, `song`: `title`; `album`: `album` (Kodi refuses `title` for albums); `artist`: `artist`; `episode`: `title` OR `tvshow` (an `or` filter, so episodes also match their show's title). Field names confirmed on the owner's box on 2026-12-01 (see "Open points").
- Order inside a kind: titles starting with the query first, then by title.
- `results` and `totals` contain every requested kind, empty when nothing matched.
- Searching inside an add-on that is not synced to the library goes through the add-on's own search folder and the keyboard (see `subscribe`); this command does not call add-ons.

### `kodi_remote/browse`

Lists one folder, paged. The integration fetches the whole folder from Kodi once, keeps it 60 s per `(entry, path)`, and pages, sorts and filters from that copy, so paging a slow add-on folder does not ask the add-on again.

| Field | Type | Default | Rule |
|---|---|---|---|
| `path` | string or null | null | null = the root (below); else a Kodi path or one of our own paths |
| `start` | int | 0 | 0 or more |
| `limit` | int | 100 | 1 to 500 |
| `sort` | object | Kodi's order | `{"by": "title" \| "year" \| "date_added" \| "rating" \| "last_played" \| "play_count" \| "runtime" \| "random", "order": "asc" \| "desc"}` |
| `filter` | object | none | `{"text": string, "watched": bool}`, both optional; `text` is a case-insensitive "contains" on the title |
| `refresh` | bool | false | true skips the 60 s copy |

```json
{"type": "kodi_remote/browse", "entry_id": "01K...", "path": "plugin://plugin.video.jellyfin/", "limit": 50}
```

```json
{
  "path": "plugin://plugin.video.jellyfin/",
  "title": "Jellyfin",
  "parent": null,
  "items": [{"...": "MediaItem"}],
  "start": 0,
  "total": 14
}
```

- `parent`: the path one level up, or null at a top level.
- Errors: `not_found` for an unknown `kodi://` path or a folder Kodi reports missing; `unauthorized` for `special://` and file-system paths from a non-administrator; `kodi_error` when Kodi refuses the path; `timeout` after 30 s for a `plugin://` folder, 10 s otherwise.
- `total`: number of items after the filter, before paging. Folders are read up to 5000 items; when Kodi reports more, the answer adds the optional `kodi_total` (Kodi's own count).
- `items`: folders and playable entries, all as `MediaItem` (C2). A folder has `browsable: true` and a `path`; a playable entry has `playable: true` and, when it is not a library item, a `file`.
- Library folders (`videodb://`, `musicdb://`, `library://`) return library items with their database `id`, so `item`, `play` with resume and `watched` work on them.
- Entries that only run an add-on action (Jellyfin's "Add server", "Settings", "Reset database", ...) are returned with `kind: "action"`, `browsable: false`, `playable: false`, so a card can hide them.

**Root** (`path` null): fixed folders, each with its path; empty ones are left out.

| Title | Path |
|---|---|
| Continue watching | `kodi://continue` |
| Next episodes | `kodi://next_episodes` |
| Recently added movies | `kodi://recent/movie` |
| Recently added episodes | `kodi://recent/episode` |
| Movies | `videodb://movies/titles/` |
| TV shows | `videodb://tvshows/titles/` |
| Music videos | `videodb://musicvideos/titles/` |
| Music | `musicdb://` |
| Library nodes (synced add-on libraries such as Jellyfin's appear here) | `library://video/` |
| Video add-ons | `kodi://addons/video` |
| Music add-ons | `kodi://addons/audio` |
| Video sources | `kodi://sources/video` |
| Music sources | `kodi://sources/music` |

**Our own paths** (`kodi://`), answered by the integration:

| Path | Content |
|---|---|
| `kodi://continue` | Movies and episodes with a resume point, newest first |
| `kodi://next_episodes` | For each show in progress, its next unwatched episode, newest first |
| `kodi://recent/movie`, `kodi://recent/episode`, `kodi://recent/album` | Recently added, newest first |
| `kodi://addons/video`, `kodi://addons/audio`, `kodi://addons/image` | Enabled add-ons with that content, each a folder with path `plugin://<addon id>/` |
| `kodi://sources/video`, `kodi://sources/music` | `Files.GetSources` |

### `kodi_remote/item`

Details of one item, for the detail sheet.

```json
{"type": "kodi_remote/item", "entry_id": "01K...", "item": {"kind": "movie", "id": 327}}
```

`item` is a `MediaRef` (C2). Answer: `{"item": MediaItem}` with the detail fields filled (`plot`, `tagline`, `genres`, `cast`, `directors`, `studios`, `mpaa`, `streams`, `trailer`, `date_added`, `last_played`). An add-on item (`{"file": ...}`) answers what `Files.GetFileDetails` gives, which may be little. Errors: an unknown id, or an add-on item Kodi has no details for, answers `not_found`.

### `kodi_remote/play`

| Field | Type | Default | Rule |
|---|---|---|---|
| `item` | MediaRef | required | a playable item, or a folder (`path`) to play all of |
| `mode` | string | `now` | `now` (replace what plays), `next` (after the current item), `queue` (end of the queue) |
| `resume` | bool or null | null | for `now` on an item with a resume point: true continues, false starts over, null lets Kodi decide |

```json
{"type": "kodi_remote/play", "entry_id": "01K...", "item": {"kind": "episode", "id": 812}, "mode": "now", "resume": true}
```

```json
{"playlist": 1, "position": 0}
```

- `playlist`: Kodi playlist id (0 music, 1 video, 2 pictures); `position`: where the item went in it.
- `tvshow` and `season` refs play the next unwatched episode (the first one when all are watched) with `now`, and queue all episodes in order with `next` and `queue`.
- Kodi calls for `now`: library items `Player.Open {"item": {"<kind>id": id}}` (`movieid`, `episodeid`, `musicvideoid`, `songid`, `albumid`, `artistid`); add-on items and files `Player.Open {"item": {"file": <file>}}`; folders `Player.Open {"item": {"directory": <path>}}`. `next` and `queue` use `Playlist.Insert` and `Playlist.Add` with the same item. When nothing plays, `next` and `queue` behave like `now`.
- `resume` on an item without a resume point is ignored (it starts from the beginning).
- Errors: `not_found` for an unknown library id; `not_playable` for an `action` entry or a ref Kodi cannot open; `kodi_error` when Kodi refuses the file.

### `kodi_remote/control`

One fixed list of actions. `value` is required where the table gives a type.

| Action | `value` | Kodi call | Needs a player |
|---|---|---|---|
| `up`, `down`, `left`, `right`, `select`, `back`, `home`, `info`, `context_menu`, `osd` | none | `Input.Up` ... `Input.ContextMenu`, `Input.ShowOSD` | no |
| `fullscreen` | none | `GUI.SetFullscreen {"fullscreen": "toggle"}` | no |
| `send_text` | `{"text": string, "done": bool}` (`done` default true) | `Input.SendText` | no |
| `activate_window` | `{"window": string, "parameters": [string]}` | `GUI.ActivateWindow` | no |
| `play_pause` | none | `Player.PlayPause` | yes |
| `stop` | none | `Player.Stop` | yes |
| `next`, `previous` | none | `Player.GoTo` | yes |
| `seek` | exactly one of `{"position": seconds}`, `{"percentage": 0..100}`, `{"step": "small_forward" \| "small_backward" \| "big_forward" \| "big_backward"}`, `{"seconds": int}` (relative) | `Player.Seek` | yes |
| `speed` | number: -32, -16, -8, -4, -2, -1, 0 (pause), 1 (normal), 2, 4, 8, 16, 32 | `Player.SetSpeed` | yes |
| `volume_set` | int 0..100 | `Application.SetVolume` | no |
| `volume_up`, `volume_down` | none | `Application.SetVolume "increment"` / `"decrement"` | no |
| `mute` | bool or none (none toggles) | `Application.SetMute` | no |
| `audio_stream` | int index, or `"next"` / `"previous"` | `Player.SetAudioStream` | yes |
| `subtitle` | int index, or `"next"` / `"previous"`; switches it on | `Player.SetSubtitle {"enable": true}` | yes |
| `subtitles_on` | bool | `Player.SetSubtitle "on"` / `"off"` | yes |
| `audio_delay` | number, -10 to 10 seconds | `Player.SetAudioDelay` (parameters from Introspect, see "Open points") | yes |
| `view_mode` | one of `normal`, `zoom`, `stretch4x3`, `widezoom`, `stretch16x9`, `original`, `stretch16x9nonlin`, `zoom120width`, `zoom110width` | `Player.SetViewMode` (parameters from Introspect, see "Open points") | yes |
| `repeat` | `off`, `one`, `all` or `cycle` | `Player.SetRepeat` | yes |
| `shuffle` | bool | `Player.SetShuffle` | yes |
| `queue_play` | int position | `Player.GoTo` | yes |
| `queue_remove` | int position | `Playlist.Remove` | no |
| `queue_move` | `{"from": int, "to": int}` | `Playlist.Swap` (stepwise) | no |
| `queue_clear` | none | `Playlist.Clear` | no |

```json
{"type": "kodi_remote/control", "entry_id": "01K...", "action": "subtitle", "value": 3}
```

Answer: `{}`. A new `subscribe` event shows the effect. `next` on the last item and `previous` on the first are passed to Kodi as they are (Kodi ignores them; no error). An action that needs a player while nothing plays answers `no_player`; a wrong `value` answers `invalid_format`. Queue actions work on the queue of the active player, else on the video queue.

### `kodi_remote/queue`

```json
{"type": "kodi_remote/queue", "entry_id": "01K..."}
```

```json
{"playlist": 1, "position": 2, "items": [{"...": "MediaItem"}]}
```

`position` is the playing item's position, or null when the queue is not playing. The queue of the active player, else the video queue; an empty queue answers `items: []`.

### `kodi_remote/watched`

```json
{"type": "kodi_remote/watched", "entry_id": "01K...", "item": {"kind": "movie", "id": 327}, "watched": true}
```

Answer: `{"item": MediaItem}` read back after the change. Works for `movie`, `episode`, `musicvideo` (`VideoLibrary.SetMovieDetails`, `SetEpisodeDetails`, `SetMusicVideoDetails`), and `tvshow` and `season`: their episodes from `VideoLibrary.GetEpisodes` (`tvshowid`, `season`), set in Kodi batch calls of at most 50. Sets `playcount` to 1 or 0 and clears the resume point. An unknown id answers `not_found`; other refs answer `not_supported`; a sync add-on such as Jellyfin for Kodi passes the change on to its server itself.

### `kodi_remote/subtitles/search`

Searches every installed subtitle add-on (`xbmc.subtitle.module`) for the playing video, all at once, each with its own timeout. Works with any subtitle add-on and needs no skin support.

| Field | Type | Default | Rule |
|---|---|---|---|
| `languages` | list of strings | Kodi setting `subtitles.languages` | Kodi language names, for example `["English", "Arabic"]` |
| `addons` | list of add-on ids | every enabled subtitle add-on | |
| `timeout` | int | 15 | seconds per add-on, 5 to 60 |

```json
{"type": "kodi_remote/subtitles/search", "entry_id": "01K..."}
```

```json
{
  "results": [
    {
      "addon": "service.subtitles.opensubtitles-com",
      "addon_name": "OpenSubtitles.com",
      "language": "Arabic",
      "language_code": "ar",
      "rating": 5,
      "label": "Arabic",
      "download": "plugin://service.subtitles.opensubtitles-com/?action=download&id=123&language=ar"
    }
  ],
  "addons": [
    {"addon": "service.subtitles.opensubtitles-com", "addon_name": "OpenSubtitles.com", "status": "ok", "count": 34, "elapsed_ms": 1040},
    {"addon": "service.subtitles.subsceneplus", "addon_name": "Subscene+", "status": "empty", "count": 0, "elapsed_ms": 2210},
    {"addon": "service.subtitles.opensubtitles", "addon_name": "OpenSubtitles.org", "status": "timeout", "count": 0, "elapsed_ms": 15000}
  ]
}
```

- Kodi call per add-on: `Files.GetDirectory("plugin://<addon>/?action=search&languages=<comma list>&preferredlanguage=<first>")`.
- `language` from the result's label, `language_code` from its flag (`art.thumb` `image://<code>/`), `rating` 0 to 5 from `art.icon`. Kodi's JSON-RPC does not give the release name, so `label` is what Kodi gives (usually the language).
- Results are ordered by the order of `languages`, then by rating, high first.
- `status`: `ok`, `empty`, `timeout` or `error` (with `message`). One add-on failing never fails the command.
- Answers `no_player` when no video plays, `not_supported` when no subtitle add-on is installed.

### `kodi_remote/subtitles/load`

```json
{"type": "kodi_remote/subtitles/load", "entry_id": "01K...", "download": "plugin://service.subtitles.opensubtitles-com/?action=download&id=123&language=ar"}
```

```json
{"subtitle": 42, "path": "/storage/.kodi/userdata/addon_data/service.subtitles.opensubtitles-com/temp/TempSubtitle.123.arabic.srt"}
```

- `download` must start with `plugin://<id>/` of an installed subtitle add-on, else `invalid_format`, and must be a `download` value that an earlier `subtitles/search` on this box returned (the last 2000 are remembered), else `invalid_format`.
- The integration calls `Files.GetDirectory(download)`, takes the one file it returns (its path as the add-on gives it, passed on unchanged), loads it with `Player.AddSubtitle`, switches to it and switches subtitles on. `subtitle` is its new index.
- Answers `no_player` when no video plays, `download_failed` when the add-on returns no file.

### `kodi_remote/home/get` and `kodi_remote/home/set`

The dashboard home and the card shortcuts of one box, kept in Home Assistant storage (`.storage/kodi_remote.home.<entry_id>`), shared by every user.

```json
{"type": "kodi_remote/home/get", "entry_id": "01K..."}
```

Answer: `{"layout": HomeLayout, "revision": 3}` (C2). A box that has none answers the default layout with `revision: 0`.

```json
{"type": "kodi_remote/home/set", "entry_id": "01K...", "layout": {"...": "HomeLayout"}, "revision": 3}
```

Answer: `{"layout": HomeLayout, "revision": 4}`. `revision` must equal the stored one, else `conflict` (someone saved in between; reload and try again). A layout that breaks the C2 rules, or a missing `revision`, answers `invalid_format`.

A plain user (not an administrator, `open_admin` off) can save a layout, but cannot add a file-system path (a `path` ref or shortcut of a system path) that is not already in the stored layout; such a layout answers `unauthorized`. Invalid shapes, over-long strings and bad ids answer `invalid_format`; a layout that fails validation on load is replaced by the default one with the stored revision kept.

### `kodi_remote/settings/get` (admin)

| Field | Type | Default | Rule |
|---|---|---|---|
| `section` | string | all | Kodi section id: `games`, `interface`, `media`, `player`, `pvr`, `services`, `system` |
| `category` | string | all | Kodi category id inside the section |
| `level` | string | `standard` | `basic`, `standard`, `advanced` or `expert` |

```json
{
  "sections": [{"id": "player", "label": "Player", "categories": [{"id": "videoplayer", "label": "Videos"}]}],
  "settings": [{"...": "SettingInfo"}]
}
```

Note: `SettingInfo.group` is always null (Kodi does not report groups); `action` settings come back with `settable` false instead of being skipped, and setting or resetting one answers `not_supported`.

### `kodi_remote/settings/set` (admin)

`{"setting": "subtitles.languages", "value": ["English", "Arabic"]}` (the field is `setting`, not `id`, because `id` is Home Assistant's own message id). The integration sets the value, reads it back and answers `{"setting": SettingInfo}`. A read-back that differs answers `setting_rejected`; an `action` setting answers `not_supported`; a value of the wrong type answers `invalid_format`.

### `kodi_remote/settings/reset` (admin)

`{"setting": "subtitles.languages"}`. Answer: `{"setting": SettingInfo}` read back.

### `kodi_remote/addons/list` (admin)

`{"type": "kodi_remote/addons/list", "entry_id": "01K...", "content": "video"}`; `content` optional: `video`, `audio`, `image`, `executable`, `subtitle`, `service`, `all` (default).

```json
{"addons": [{"id": "plugin.video.jellyfin", "name": "Jellyfin", "type": "xbmc.python.pluginsource", "content": ["video", "audio"], "version": "2.2.0", "enabled": true, "summary": "...", "thumb": "/api/kodi_remote/image/...", "path": "plugin://plugin.video.jellyfin/"}]}
```

`path` is set for add-ons that can be browsed; null otherwise.

### `kodi_remote/addons/execute` (admin)

`{"addon": "script.xbmcbackup", "params": {"mode": "backup"}}`; `params` optional (object, or a string passed as is). Answer: `{}`. Answers `not_found` for an add-on that is not installed.

### `kodi_remote/addons/enable` (admin)

`{"addon": "service.subtitles.opensubtitles", "enabled": false}`. Answer: `{"enabled": false}` read back. An add-on that is not installed answers `not_found`.

### `kodi_remote/system` (admin)

`{"action": "scan_video"}`; `action` is one of `reboot`, `shutdown`, `suspend`, `hibernate`, `quit`, `scan_video`, `scan_music`, `clean_video`, `clean_music`. Answer: `{}`. `suspend` and `hibernate` answer `not_supported` when `System.GetProperties` says the box cannot do them.

### `kodi_remote/backup/list` (admin)

```json
{
  "backups": [{"name": "20260918102233.tar", "path": "/storage/backup/20260918102233.tar", "date": "2026-09-18T10:22:33+03:00", "size": 104857600}],
  "backup_addon": null
}
```

- `backups`: files in `/storage/backup/` (CoreELEC and LibreELEC), newest first; an empty list when the folder does not exist.
- `backup_addon`: `"script.xbmcbackup"` when the Backup add-on is installed and enabled, else null.

### `kodi_remote/backup/run` (admin)

Runs the Backup add-on (`Addons.ExecuteAddon {"addonid": "script.xbmcbackup", "params": {"mode": "backup"}}`). Answer: `{}`. Answers `not_supported` when it is not installed. Starting CoreELEC's own backup remotely is not known to be possible; if a way is found, it is added here.

### `kodi_remote/raw` (always admin)

`{"method": "JSONRPC.Version", "params": {}}`. Answer: `{"result": <Kodi's result>}`. A Kodi error answers `kodi_error`. The option `open_admin` does not open this command.

## C2 Data shapes

Fields are always present; a value Kodi does not give is `null` (or an empty list for list fields). Clients ignore fields they do not know.

### `MediaRef`

What the cards send to point at something. Exactly one of these forms:

| Form | Use |
|---|---|
| `{"kind": "movie" \| "tvshow" \| "season" \| "episode" \| "musicvideo" \| "artist" \| "album" \| "song" \| "set", "id": int}` | a library item |
| `{"file": string}` | a playable file or add-on entry (`plugin://...`, a path in a source, a URL) |
| `{"path": string}` | a folder (play: all of it, in order) |

A `MediaItem` gives its own ref: `kind` and `id` when `id` is not null, else `file` when `playable`, else `path`.

### `MediaItem`

```json
{
  "kind": "movie",
  "id": 327,
  "title": "The Odyssey",
  "subtitle": "2026",
  "year": 2026,
  "runtime": 10800,
  "rating": 7.9,
  "art": {"poster": "/api/kodi_remote/image/01K...?u=image%3A%2F%2F...&authSig=...", "fanart": "/api/kodi_remote/image/...", "thumb": null, "clearlogo": null},
  "resume": {"position": 1840.0, "total": 10800.0},
  "watched": false,
  "playable": true,
  "browsable": false,
  "path": null,
  "file": "plugin://plugin.video.jellyfin/movies/?filename=...&id=...&dbid=327&mode=play",
  "source": "library",
  "show": null,
  "season": null,
  "episode": null,
  "artist": null,
  "album": null
}
```

| Field | Type | Meaning |
|---|---|---|
| `kind` | string | `movie`, `set`, `tvshow`, `season`, `episode`, `musicvideo`, `artist`, `album`, `song`, `genre`, `video`, `audio`, `picture`, `folder`, `addon`, `action` |
| `id` | int or null | database id for library kinds; null for add-on items, files and folders |
| `title` | string | display title (formatting tags removed) |
| `subtitle` | string or null | one short line made by the integration: year for movies, `S01E02 · Show` for episodes, `Artist · Album` for songs, add-on name for add-ons, Kodi's `label2` otherwise |
| `year`, `runtime`, `rating` | int, seconds, float 0..10 | |
| `art` | object | keys `poster`, `fanart`, `thumb`, `clearlogo`, each a signed picture URL (C5 picture proxy) or null |
| `resume` | object or null | `{"position", "total"}` in seconds when a resume point exists |
| `watched` | bool or null | play count above 0; null where Kodi keeps no count |
| `playable` | bool | `play` accepts it |
| `browsable` | bool | `browse` accepts its `path` |
| `path` | string or null | folder to `browse` (for `tvshow`, `season`, `artist`, `album`, `set`, `genre`, `folder`, `addon`); for library kinds `videodb://tvshows/titles/<id>/`, `videodb://tvshows/titles/<id>/<season>/`, `videodb://movies/sets/<id>/`, `musicdb://artists/<id>/`, `musicdb://albums/<id>/` |
| `file` | string or null | what Kodi plays; null for a library item whose file is an `http://` or `https://` address (a synced song can point straight at the media server, with its address and token), which plays by `kind` + `id` instead |
| `source` | string | `library`, `files`, or the add-on id the entry came from (`plugin.video.jellyfin`) |
| `show`, `season`, `episode` | string, int, int | episodes and seasons |
| `artist`, `album` | string | songs, albums, music videos |

Detail fields, filled only by `kodi_remote/item` (null or empty elsewhere): `plot`, `tagline`, `genres` (list), `directors` (list), `studios` (list), `mpaa`, `trailer`, `date_added`, `last_played`, `cast` (list of `{"name", "role", "thumb"}`), `streams` (`{"video": [{"codec", "width", "height", "hdr", "aspect"}], "audio": [Stream], "subtitle": [Stream]}`), `episodes` (int, for shows and seasons), `watched_episodes` (int).

### `Stream`

One audio track or subtitle.

```json
{"index": 2, "language": "ara", "name": "Arabic", "codec": "dtshd_ma", "channels": 6, "default": false, "forced": false, "impaired": false, "original": false, "external": false}
```

`codec` and `channels` are null for subtitles; `external` is true for a subtitle loaded from a file (`Player.AddSubtitle`) or found beside the video. The card builds its own label from these fields.

### `PlayerState`

```json
{
  "state": "playing",
  "player": {"id": 1, "type": "video"},
  "item": {"...": "MediaItem"},
  "position": 1840.2,
  "duration": 10800.0,
  "speed": 1,
  "updated_at": "2026-12-01T21:04:05+03:00",
  "can_seek": true,
  "audio_streams": [{"...": "Stream"}],
  "current_audio": 0,
  "subtitles": [{"...": "Stream"}],
  "current_subtitle": 7,
  "subtitles_on": true,
  "audio_delay": 0.0,
  "view_mode": "normal",
  "repeat": "off",
  "shuffle": false,
  "queue_position": 0,
  "queue_length": 1,
  "tech": {
    "resolution": "4K",
    "hdr": "dolbyvision",
    "video_codec": "hevc",
    "video_decoder": "am-h265",
    "fps": 23.976,
    "audio_codec": "dtshd_ma",
    "channels": 6,
    "passthrough": true,
    "screen": "3840x2160 @ 23.98 Hz"
  }
}
```

| Field | Meaning |
|---|---|
| `state` | `off` (Kodi cannot be reached), `idle` (nothing plays), `playing`, `paused`, `buffering` (Kodi's `Player.Caching` is true) |
| `player` | the active player, or null; `type` is `video`, `audio` or `picture` |
| `item` | what plays, as a `MediaItem`; an add-on item has `id` null and `kind` `video` or `audio` |
| `position`, `duration`, `updated_at` | position at `updated_at`; the client moves it forward by `speed` |
| `speed` | 0 paused, 1 normal, negative rewinds |
| `current_audio`, `current_subtitle` | the `index` of the current stream, or null |
| `tech` | from `XBMC.GetInfoLabels`: `VideoPlayer.VideoResolution`, `VideoPlayer.HdrType` (null for SDR), `VideoPlayer.VideoCodec`, `Player.Process(videodecoder)`, `Player.Process(videofps)`, `VideoPlayer.AudioCodec`, `VideoPlayer.AudioChannels`, `Player.Process(audiodecoder)` (passthrough when it starts with `pt-`), `System.ScreenResolution`; null while nothing plays |

When `state` is `off` or `idle`, every other field is null, 0, false or an empty list.

### `KodiState`

```json
{
  "available": true,
  "connection": "polling",
  "player": {"...": "PlayerState"},
  "window": {"id": 10000, "name": "home"},
  "keyboard": {"title": "Search", "type": "keyboard", "value": ""},
  "volume": {"level": 80, "muted": false},
  "updated_at": "2026-12-01T21:04:05+03:00"
}
```

- `window`: Kodi's current window (`GUI.GetProperties currentwindow`), id and lower-case name, or null when offline.
- `keyboard`: null, or the open keyboard prompt (`Input.OnInputRequested` over the websocket; while polling, the keyboard window `10103` being active, with the title from `Control.GetLabel` where Kodi gives it). `type` is `keyboard`, `number`, `date`, `time`, `ip` or `password`.

### `SettingInfo`

```json
{
  "id": "subtitles.languages",
  "label": "Languages to download subtitles for",
  "help": "...",
  "section": "player",
  "category": "subtitles",
  "group": 2,
  "type": "list",
  "value": ["English", "Arabic"],
  "default": ["English"],
  "enabled": true,
  "settable": true,
  "level": "standard",
  "parent": null,
  "control": {"type": "list", "format": "string", "multiselect": true},
  "options": [{"label": "English", "value": "English"}],
  "minimum": null,
  "maximum": null,
  "step": null
}
```

`type` is `boolean`, `integer`, `number`, `string`, `list`, `path`, `addon` or `action`. `settable` is false for `action` settings (Kodi cannot run them over JSON-RPC) and for disabled ones. `options` lists fixed choices when Kodi gives them, else null.

### `HomeLayout`

```json
{
  "version": 1,
  "rows": [
    {"id": "continue", "title": null, "path": "kodi://continue", "style": "landscape", "limit": 20},
    {"id": "jf-home-videos", "title": "Home videos", "path": "plugin://plugin.video.jellyfin/?mode=browse&type=homevideos&id=...", "style": "poster", "limit": 40}
  ],
  "shortcuts": [
    {"id": "movies", "title": "Movies", "path": "videodb://movies/titles/", "icon": "mdi:movie"}
  ],
  "pinned": [
    {"id": "p1", "title": "Some film", "ref": {"kind": "movie", "id": 327}}
  ]
}
```

- `rows`: dashboard home rows, in order. `path` is any path `browse` accepts. `title` null uses the folder's own title. `style`: `poster`, `landscape`, `square` or `list`. `limit` 1 to 100.
- `shortcuts`: buttons on the cards and the dashboard that open a folder (any library node or pinned add-on folder). `icon` is an `mdi:` name or null.
- `pinned`: single items shown as a row "Pinned".
- `id`: unique inside its list, 1 to 64 characters `[a-z0-9_-]`. At most 30 rows, 30 shortcuts, 100 pinned items.
- Default layout (`revision` 0): rows Continue watching, Next episodes, Recently added movies, Recently added episodes; shortcuts Movies, TV shows, Music, Video add-ons; nothing pinned.

## C3 Fixtures

Recorded answers of a real Kodi box, used by the tests and the simulator.

- A recording is a folder `<date>-<box>/` with `introspect.json` (the answer of `JSONRPC.Introspect`), `notes.md` (what was playing, which add-ons, what was done) and one file per call: `<Method.Name>__<hash>.json`, where `<hash>` is the first 8 hex digits of the SHA-256 of the canonical JSON of `params` (sorted keys, no spaces). When the same call was recorded in more than one state, the first file keeps this name and the others add the state: `<Method.Name>__<hash>__<state>.json`.
- One call file:

```json
{"method": "Player.GetProperties", "params": {"playerid": 1, "properties": ["speed"]}, "result": {"speed": 1}, "error": null, "elapsed_ms": 18, "recorded": "2026-12-01T18:04:05Z", "state": "playing"}
```

  Fixtures record `recorded` in UTC (raw captures may keep local time). `state` names the box's situation during the call (`idle`, `playing`, `paused`, ...), so one method can have answers for several situations.
- Raw recordings hold private data and stay out of this repository. `tools/sanitize_capture.py` turns them into `tests/fixtures/kodi21/`: it replaces IP addresses, host names, server ids, user names, Jellyfin item ids and personal titles (family videos, home folders) with stable placeholders (`192.0.2.10`, `server-1`, `user-1`, `item-0001`, `Family video 1`). `--check <folder>` fails when anything private is left.
- The simulator (`tools/kodi_sim/`) answers from these fixtures over HTTP JSON-RPC with basic auth on `127.0.0.1`, keeps a small player state (open, play, pause, seek, streams, queue, stop), records every write for the tests to read, serves `/image/`, and can send websocket notifications, including `Input.OnInputRequested`. In a pytest test, import the `kodi_sim` and `kodi_client` fixtures from `tools.kodi_sim.pytest_plugin` into a `conftest.py` (as `tests/sim/conftest.py` does); they open a real socket on `127.0.0.1`, so the Home Assistant pytest plugin needs its `socket_enabled` fixture, which `kodi_sim` already requests. Outside pytest, run `python -m tools.kodi_sim --fixtures tests/fixtures/kodi21` from the `source-code` folder.

## C4 Front-end files

Plain JavaScript ES modules, no build step, no framework. Shipped in `custom_components/kodi_remote/www/` and served by the integration.

| File | Element or role | CSS prefix |
|---|---|---|
| `www/kodi-card.js` | `<kodi-card>`, the one Kodi card (remote and media together), and its editor `<kodi-card-editor>` in `www/kodi-card-editor.js` | `kk-` |
| `www/kodi-media-card.js` | `<kodi-media-card>` and its editor `<kodi-media-card-editor>` | `kmc-` |
| `www/kodi-remote-card.js` | `<kodi-remote-card>` and its editor `<kodi-remote-card-editor>` | `krc-` |
| `www/card/<tab>.js` | one file per card tab or sheet (`now`, `streams`, `subtitles`, `remote`, `keyboard`, `search`, and `faces`, the pieces the Kodi card's two layouts share: options, strip, pins, keys, dock, idle view) | `kc-<tab>-`, `kk-` for `faces` |
| `www/kodi-panel.js` | `<kodi-remote-panel>`, the sidebar dashboard | `kp-` |
| `www/panel/<view>.js` | one file per dashboard view (`home`, `movies`, `tv`, `music`, `addons`, `files`, `queue`, `settings`, `system`, `detail`) | `kp-<view>-` |
| `www/shared/*.js` | shared pieces: `api.js` (the C1 calls), `state.js` (subscription and position clock), `format.js`, `icons.js`, `sheet.js`, `tokens.css` | `ks-` |

- Rule: a tab or view file changes only its own file; `www/shared/` changes go through the lead of the project, since every view depends on it.
- URLs: static files under `/kodi_remote_static/` (cache-busted with `?v=<version>`). The two cards are registered as Lovelace resources automatically. The sidebar page is `/kodi-remote`, title "Kodi", icon `mdi:kodi`, visible to every user, shown when any entry has `show_panel` on. More than one Kodi box: a box picker at the top right of the page lists every entry from `kodi_remote/entries` with its name and state; the selected box is kept in the URL (`/kodi-remote?entry=<entry_id>`) and per browser (`localStorage` key `kodi.entry`); without either, the first available entry with `panel` on is shown.
- **Kodi card YAML** (`type: custom:kodi-card`; every option but `entity` is optional, a wrong value falls back to its default):

  | Option | Values | Default | Meaning |
  |---|---|---|---|
  | `entity` | a Kodi `media_player` | required | the box; found through the entity's `device_id` |
  | `name` | text | the entity's name | header title |
  | `layout` | `faces`, `tabs` | `faces` | layout of a narrow card (under 600 px): Remote face and Now face, or tabs |
  | `show` | `{poster, times, volume, clock}`, each true or false | all true | poster pictures; position and remaining time; volume rows; "ends HH:MM" |
  | `buttons` | list of `back`, `home`, `info`, `menu`, `keyboard`, `subtitles`, `audio`, `player`, `stop`, `queue`, `fullscreen`, `power` (in order, no repeats) | `[keyboard, back, home, info, menu]` | the dock (5 per row; in Tabs, narrow: a 3-per-row key grid in the Remote tab) |
  | `auto_switch` | true or false | true | the Now view shows when playback starts, the remote when it stops |
  | `idle_now` | `show`, `hide` | `show` | Tabs, narrow: the Now tab while nothing plays shows Continue watching, or is left out |
  | `tabs` | list of `now`, `remote`, `library`, `search` (order and which) | all four | Tabs layout, narrow |

  ```yaml
  type: custom:kodi-card
  entity: media_player.living_room_kodi
  layout: faces
  buttons: [keyboard, back, home, info, menu]
  ```

  The card is a fixed height (664 px narrow, 600 px wide; `--kodi-card-height` overrides) and measures its own width: at 600 px or wider both layouts show what plays on the left and the remote on the right with the dock below. Errors of actions go to Home Assistant's toast (`hass-notification`).
- Card configuration: `{"type": "custom:kodi-media-card", "entity": "media_player.living_room_kodi"}` (likewise `custom:kodi-remote-card`; both stay until v1.0.0). The card finds its box through the entity's `device_id` (`hass.entities`) and the other entities of the box by `translation_key` (C5). It never needs a host or a password.
- Colours, sizes and fonts come only from Home Assistant theme variables and `www/shared/tokens.css`, so the cards follow light and dark themes.

## C5 Entities, services and configuration

### Device

One device per Kodi box: identifier `("kodi_remote", <uuid>)`, manufacturer "Kodi" (XBMC Foundation), model from `System.FriendlyName` / the OS (`CoreELEC`, `LibreELEC`, `Android`, ...), `sw_version` the Kodi version (`21.2`), `configuration_url` none (no address is ever exposed). `<uuid>` comes from zeroconf (`uuid` in the `_xbmc-jsonrpc-h._tcp.local.` record) or, for a manual setup, `mac-<address>` from `XBMC.GetInfoLabels ["Network.MacAddress"]` (lower case, no separators; Kodi does not expose `services.deviceuuid` over JSON-RPC, see "Open points"); the config entry's unique id is the same value. A zeroconf discovery whose host and port match a manual entry updates that entry instead of adding a second one.

### Entities

Every entity has `has_entity_name: true` and a `translation_key`; its unique id is `<uuid>_<translation_key>`, except the media player, whose unique id is `<uuid>`. Cards find entities by device and `translation_key`, never by entity id.

| `translation_key` | Platform | Category | On by default | State and attributes |
|---|---|---|---|---|
| `player` | media_player | | yes | below |
| `remote` | remote | | yes | `on` while Kodi answers, else `off` |
| `audio_track` | select | | yes | current audio track label; options rebuilt for each item (`2. Arabic DTS-HD MA 5.1`); unavailable when nothing plays |
| `subtitle` | select | | yes | current subtitle label or `Off`; options `Off` plus every subtitle |
| `now_video` | sensor | | yes | `4K Dolby Vision HEVC 23.976`; attributes `resolution`, `hdr`, `video_codec`, `video_decoder`, `fps`, `screen`; `None` when nothing plays |
| `now_audio` | sensor | | yes | `DTS-HD MA 5.1 passthrough`; attributes `audio_codec`, `channels`, `passthrough`, `language` |
| `window` | sensor | | no | Kodi's current window name; attribute `window_id` |
| `movies`, `tv_shows`, `episodes`, `albums`, `songs` | sensor | diagnostic | no | library counts, refreshed every 30 min and after a scan |
| `scan_video`, `scan_music`, `clean_video`, `clean_music` | button | config | yes | library maintenance |
| `reboot` | button | config | yes | device class `restart` |
| `notify` | notify | | yes | `send_message(message, title)` shows `GUI.ShowNotification` on the TV (title default "Home Assistant", 5 s) |

**Media player `player`.**
- States: `off` (Kodi cannot be reached), `idle` (reachable, nothing plays), `playing`, `paused`, `buffering`.
- Features: turn on, turn off, play, pause, stop, previous, next, seek, volume set, volume step, volume mute, shuffle set, repeat set, play media, browse media, search media, media enqueue, clear playlist.
- Attributes: `media_content_id`, `media_content_type` (`movie`, `tvshow` for episodes, `music`, `video`), `media_title`, `media_series_title`, `media_season`, `media_episode`, `media_artist`, `media_album_name`, `media_duration`, `media_position`, `media_position_updated_at`, `volume_level`, `is_volume_muted`, `shuffle`, `repeat`, `app_name` ("Kodi").
- `play_media`: `media_content_type` `movie`, `episode`, `tvshow`, `season`, `musicvideo`, `song`, `album`, `artist` with the database id as `media_content_id` (as Home Assistant's built-in Kodi integration), or `file`, `url`, `video`, `music`, `directory` with a Kodi path or URL; `media-source://` ids are resolved first. `enqueue` `play`/`replace` = `now`, `next` = `next`, `add` = `queue`.
- Media browser: ids are Kodi paths (the root of `browse`), so library, add-on folders and sources all show in Home Assistant's media browser. `search_media` uses `kodi_remote/search`.
- `turn_off` does what the option `turn_off_action` says: `none` (default; fires the device trigger only), `quit`, `shutdown`, `suspend`, `hibernate`, `reboot`. `turn_on` fires the device trigger `turn_on` (Kodi cannot be woken over JSON-RPC; an automation does it, as with the built-in integration). With the option `wake_mac` set, `turn_on` also sends one Wake-on-LAN magic packet (UDP, port 9, to the option `wake_broadcast`, default `255.255.255.255`) at the same time; a packet that cannot be sent raises a translated error after the trigger has fired. Both options are optional and never reach a log or diagnostics.
- Device triggers: `turn_on`, `turn_off`; the events behind them are `kodi_remote.turn_on` and `kodi_remote.turn_off`.
- Deviations settled in P2.S5: `media_content_id` is the database id only (or null; a file path or address is never put in a state attribute, because attributes are visible to every user); the picture comes through Home Assistant's own `entity_picture` proxy, which reads it from our signed picture proxy; a container (show, season, album, folder) is played as a Kodi `directory` in order, not as "next unwatched episode"; the events are `kodi_remote.turn_on` and `kodi_remote.turn_off`; non-administrators cannot reach file-system paths through `play_media`, the media browser or the actions (same allow-list as C1), and `call_method` is administrator-only; `remote.send_command` checks authorisation for the whole sequence before the first key and refuses delays that add up to more than 60 s.

**Remote `remote`.** `send_command` keys: `up`, `down`, `left`, `right`, `select`, `back`, `home`, `info`, `menu` (Kodi's context menu, `Input.ContextMenu`), `osd`, `play_pause`, `stop`, `next`, `previous`, `volume_up`, `volume_down`, `mute`, `fullscreen`. Any other command is sent as a Kodi action name with `Input.ExecuteAction` (for example `screenshot`, `togglewatched`); an unknown action raises `invalid_format`. `num_repeats` and `delay_secs` are honoured. `turn_on` and `turn_off` behave as on the media player.

### Actions (services)

Every action targets `kodi_remote` media player entities (`target: entity_id` or device). Actions with a response return it keyed by entity id, as Home Assistant does for entity actions.

| Action | Fields | Response |
|---|---|---|
| `kodi_remote.call_method` | `method` (string, required), `params` (object, optional); any other field is added to `params` (compatible with `kodi_remote.call_method`); administrators only (see below) | optional: `{"result": ...}`; also fires the event `kodi_remote_call_method_result` |
| `kodi_remote.play_item` | `kind` + `id`, or `file`, or `path` (a `MediaRef`); `mode` `now`/`next`/`queue` (default `now`); `resume` bool | none |
| `kodi_remote.add_to_playlist` | a `MediaRef` as above; `position` `next` or `end` (default `end`) | none |
| `kodi_remote.send_text` | `text` (string, required), `done` (bool, default true) | none |
| `kodi_remote.execute_action` | `action` (Kodi action name, required) | none |
| `kodi_remote.activate_window` | `window` (string, required), `parameters` (list of strings) | none |
| `kodi_remote.search` | `query` (required), `kinds`, `limit` (as `kodi_remote/search`) | required: the `kodi_remote/search` answer |
| `kodi_remote.search_subtitles` | `languages`, `addons`, `timeout` (as `kodi_remote/subtitles/search`) | required: the `kodi_remote/subtitles/search` answer |
| `kodi_remote.load_subtitle` | `download` (string, required) | optional: the `kodi_remote/subtitles/load` answer |

- Errors from actions are raised as `ServiceValidationError` (wrong input, `no_player`, `not_playable`) or `HomeAssistantError` (Kodi unreachable, Kodi error, timeout), with a translated message whose key is the error code from [Errors](#errors).
- Event `kodi_remote_call_method_result` (same data as the event of the built-in Kodi integration, which has no `kodi_remote_` prefix): `{"result": ..., "result_ok": bool, "input": {"method": ..., "params": ...}, "entity_id": ...}`. Home Assistant lets only administrators subscribe to this event; the response is the way for everyone else.
- `call_method` runs any Kodi method, so a call made by a logged-in user who is not an administrator answers `unauthorized` (as `kodi_remote/raw`; `open_admin` does not open it). Calls without a user (automations, scripts started by Home Assistant) are allowed. The other actions are open to every user, as in the built-in integration.

### Configuration

**Config flow.** Two ways in, each ending with a version check (JSON-RPC 13 or newer, `JSONRPC.Version`) and a permission check (`JSONRPC.Permission`; `ReadData` and `ControlPlayback` are required, the others turn their features off):
1. Zeroconf `_xbmc-jsonrpc-h._tcp.local.` (Kodi's web server announces itself): asks only for user name and password.
2. Manual: host, port (8080), SSL (off), user name, password.

The domain is `kodi_remote`, beside Home Assistant's built-in `kodi` (DECISIONS #21): the two never share an entry, a device, an entity or an action, and this integration never loads, changes or imports an entry of the built-in one (the owner adds the box again). Both answer the same zeroconf type `_xbmc-jsonrpc-h._tcp.local.`; ignore the built-in discovery when this integration is used. Unique ids are `<uuid>` (the player) and `<uuid>_<key>` (every other entity). `call_method` keeps the built-in fields (`method` plus the other fields as parameters); `add_to_playlist` takes the built-in `media_type` with `media_id` or `media_name` (and `artist_name`) as well as this integration's `kind`, `id`, `file`, `path`. An entry with `ws_port: null` polls only. Not carried over from the built-in integration: the `kodi_keypress` event, and `call_method` for logged-in users who are not administrators (Q10).

Reauthentication when Kodi answers 401; reconfiguration of host and port.

**Entry data:** `host`, `port`, `ssl`, `username`, `password`, `ws_port` (9090), `mac` (the box's MAC address, kept to check identity on reconfigure; redacted in diagnostics). Stored only in Home Assistant's config entry; diagnostics redact host, user name, password and uuid.

**Options:**

| Option | Default | Meaning |
|---|---|---|
| `scan_interval_active` | 1 s | polling while a card or the dashboard is subscribed or something plays (0.5 to 5 s) |
| `scan_interval_idle` | 10 s | polling otherwise (5 to 60 s) |
| `use_websocket` | true | use Kodi's port 9090 for push when it answers; polling covers it when not |
| `show_panel` | true | show the sidebar dashboard |
| `open_admin` | false | let every user use the admin commands of C1 (not `raw`) |
| `turn_off_action` | `none` | `none`, `quit`, `shutdown`, `suspend`, `hibernate`, `reboot` |
| `subtitle_timeout` | 15 s | default per add-on timeout for subtitle search (5 to 60 s) |

### Picture proxy

`GET /api/kodi_remote/image/<entry_id>?u=<url-encoded Kodi image URL>&authSig=<signature>`

- Every picture URL in C1 and C2 is already signed (Home Assistant `async_sign_path`, valid 24 h), so an `<img>` tag can load it without a token; an unsigned or expired request answers 401.
- `u` must be an `image://` URL that Kodi gave; anything else answers 400. The integration fetches `GET /image/<u>` from Kodi with its login and never passes the login or the address to the browser.
- Pictures are kept in memory, at most 64 MB per entry, least recently used dropped first; at most 10 MB per picture (larger answers 413). Answers carry `Cache-Control: private, max-age=86400`.

## Errors

Codes used in C1 error messages and as translation keys of action errors. Home Assistant's own codes come first.

| Code | When |
|---|---|
| `invalid_format` | a field is missing, of the wrong type or out of range (Home Assistant's own code for schema errors) |
| `not_found` | unknown `entry_id`/`device_id`, entry not loaded, unknown library id, add-on not installed |
| `unauthorized` | an admin command from a user who is not allowed |
| `kodi_unreachable` | Kodi does not answer (box off, asleep, wrong address) |
| `kodi_auth` | Kodi answered 401 (user name or password changed); a reauthentication flow starts |
| `kodi_error` | Kodi answered a JSON-RPC error; `message` carries Kodi's code and message |
| `timeout` | Kodi or an add-on did not answer within the limit |
| `no_player` | the action needs something playing and nothing plays |
| `not_playable` | the item cannot be played (an add-on action, a folder Kodi cannot open) |
| `not_supported` | the box or its add-ons cannot do it (no subtitle add-on, no Backup add-on, suspend not available) |
| `setting_rejected` | Kodi kept a different value than the one set |
| `download_failed` | a subtitle add-on returned no file |
| `conflict` | `home/set` with an old `revision` |

## Open points for the capture (P1.S2)

Checked on the owner's box (Kodi 21.2, JSON-RPC 13.5) on 2026-12-01; the recording behind these answers is `tests/fixtures/kodi21/`.

- `Settings.GetSettingValue services.deviceuuid` is readable (manual setup uuid).
  - **No.** Kodi answers error -32602 "Invalid params", and the setting is not in `Settings.GetSettings` at level `expert`. The C5 manual setup needs another source for `<uuid>`. `XBMC.GetInfoLabels ["Network.MacAddress"]` does answer; zeroconf was not recorded.
- `Files.GetDirectory` with `videodb://movies/titles/`, `musicdb://` and `library://video/` returns `id` and `type` for library items.
  - **Yes for items, no for menu folders.** `videodb://` movies, TV shows and episodes, and `musicdb://` artists, albums and songs, carry `id` and `type`. Season and movie set folders carry `id` but `type` `unknown`. The folders of `musicdb://` itself, `library://video/` and library nodes have neither; a node's `all.xml/` lists items with `id` and `type`. The `file` of a synced show is an add-on folder (`plugin://...`), so folder paths are built from `id`. The `file` of a synced song can be an `http://` address of the media server.
- `XBMC.GetInfoBooleans ["Player.Caching"]` while a film starts (the `buffering` state).
  - **True, but briefly.** About 0.3 to 0.4 s, and only after the player is already active (film: 2.3 s after the active player appeared, 4.3 s after `Player.Open`; add-on video: 0.2 s after it, 1.8 s after `Player.Open`). Before that, `Player.HasMedia` can be true while `Player.GetActivePlayers` is still empty, for about 1 s. Polling at 1 s will usually miss `buffering` at a start.
- The title of the open keyboard while polling (window 10103).
  - `XBMC.GetInfoLabels ["Control.GetLabel(311)"]` gives the heading (recorded: `Title`) while `GUI.GetProperties` shows window 10103 "Virtual keyboard". `Control.GetLabel(312)` was empty with nothing typed; whether it gives typed text is not known. The keyboard was opened from the videos window's filter dialog (window 10152).
- The search filter field names per kind (`title`, `artist`, `tvshow`) for `VideoLibrary.Get*` and `AudioLibrary.Get*`.
  - `movie`, `tvshow`, `musicvideo`, `song`: `title`. `artist`: `artist`. `episode`: an `or` of `title` and `tvshow` works. `album`: the field is **`album`**; `title` is refused with error -32602. This replaces `title` for albums in the C1 `kodi_remote/search` match rule.
- The parameters of `Player.SetAudioDelay` and `Player.SetViewMode` (the survey proved only that `GetAudioDelay` and `GetViewMode` take no `playerid`).
  - From `JSONRPC.Introspect` (not called on the box): `Player.SetAudioDelay {"playerid": int, "offset": seconds | "increment" | "decrement"}`, offset a multiple of 0.025 within -10 to 10. `Player.SetViewMode {"viewmode": name}` with no `playerid`; the names are the nine in C1, or an object with `zoom`, `pixelratio`, `verticalshift`, `nonlinearstretch`. `Player.GetAudioDelay` answers `{"offset"}`; `Player.GetViewMode` answers `{"viewmode", "zoom", "pixelratio", "verticalshift", "nonlinearstretch"}`.

Also seen in the recording:

- While nothing plays, `VideoPlayer.*` info labels can still hold the last film's values: `tech` must follow the player state, not the labels.
- Some info labels answer `Busy` the first time (`System.OSVersionInfo`).
- A subtitle add-on may answer error -32602 instead of an empty list, and another may not answer within 15 s.
- An add-on item that plays has `type` `unknown` and no `id` in `Player.GetItem`.
- Fixture file names: when the same method and params were recorded in more than one state, the first has the plain C3 name and the others add `__<state>` (`<Method.Name>__<hash>__<state>.json`).
