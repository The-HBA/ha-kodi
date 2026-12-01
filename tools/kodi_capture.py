"""
Record a Kodi box's JSON-RPC answers into a private capture folder.

One folder `<date>-<box>/` per recording, with `introspect.json`, `notes.md` and one file per
call (see docs/contracts.md, C3). Raw recordings hold private data: keep them out of the public
repository and turn them into test fixtures with `tools/sanitize_capture.py`.

The login is read from a `.env` file (`kodi_host`, `kodi_port`, `kodi_user`, `kodi_pass`). It is
never written to a file or printed: anything Kodi answers that repeats it is replaced before
saving.

The box is only read. With `--playback` two items are also played briefly, tracks are switched
and playback is stopped; nothing is touched when something is already playing. No Kodi setting
is ever changed.
"""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import http.client
import json
from pathlib import Path
import sys
import time
from typing import Any

LOCAL_TIME = timezone(timedelta(hours=3))
ROOT = Path(__file__).resolve().parent.parent.parent
JELLYFIN = "plugin://plugin.video.jellyfin/"
SECRET_SETTINGS = {
    "services.webserverusername": "<redacted-user>",
    "services.webserverpassword": "<redacted-pass>",
    "services.webserverport": "<redacted-port>",
}


def load_env(path: Path) -> dict[str, str]:
    """Read KEY=value lines from the .env file."""
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.lstrip().startswith("#"):
            values[key.strip()] = value.strip().strip("\"'")
    missing = [k for k in ("kodi_host", "kodi_port", "kodi_user", "kodi_pass") if not values.get(k)]
    if missing:
        sys.exit(f"{path.name} lacks: {', '.join(missing)}")
    return values


def params_hash(params: dict[str, Any]) -> str:
    """First 8 hex digits of the SHA-256 of the canonical JSON of the params."""
    canonical = json.dumps(params, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()[:8]


def call_filename(folder: Path, method: str, params: dict[str, Any], state: str) -> Path:
    """
    Pick the file for one call.

    The plain name `<method>__<hash>.json` goes to the first recording; the same call recorded
    again in another state gets `<method>__<hash>__<state>.json`.
    """
    stem = f"{method}__{params_hash(params)}"
    plain = folder / f"{stem}.json"
    if not plain.exists() or json.loads(plain.read_text(encoding="utf-8"))["state"] == state:
        return plain
    return folder / f"{stem}__{state}.json"


class Scrubber:
    """Replace the login wherever Kodi repeats it."""

    def __init__(self, env: dict[str, str]) -> None:
        self.host = env["kodi_host"]
        self.port = env["kodi_port"]
        self.user = env["kodi_user"]
        self.password = env["kodi_pass"]

    def text(self, value: str) -> str:
        value = value.replace(f"{self.host}:{self.port}", "<redacted-host>:<redacted-port>")
        value = value.replace(self.host, "<redacted-host>")
        if value == self.user:
            return "<redacted-user>"
        value = value.replace(f"{self.user}:{self.password}@", "<redacted-user>:<redacted-pass>@")
        if len(self.password) >= 4:  # noqa: PLR2004 - shorter would match ordinary text
            return value.replace(self.password, "<redacted-pass>")
        return "<redacted-pass>" if value == self.password else value

    def __call__(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, list):
            return [self(v) for v in value]
        if isinstance(value, dict):
            cleaned = {self.text(k): self(v) for k, v in value.items()}
            secret = SECRET_SETTINGS.get(str(value.get("id")))
            if secret:
                for key in ("value", "default"):
                    if key in cleaned:
                        cleaned[key] = secret
            return cleaned
        return value


class Recorder:
    """JSON-RPC over HTTP, saving every call it makes with `record=True`."""

    def __init__(self, env: dict[str, str], folder: Path) -> None:
        self.scrub = Scrubber(env)
        self.folder = folder
        token = base64.b64encode(f"{env['kodi_user']}:{env['kodi_pass']}".encode()).decode()
        self._headers = {"Authorization": f"Basic {token}", "Content-Type": "application/json"}
        self._host, self._port = env["kodi_host"], int(env["kodi_port"])
        self.count = 0

    def _request(self, method: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        connection = http.client.HTTPConnection(self._host, self._port, timeout=timeout)
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        try:
            connection.request("POST", "/jsonrpc", body, self._headers)
            response = connection.getresponse()
            if response.status != http.client.OK:
                return {"error": {"message": f"HTTP {response.status}"}}
            return json.loads(response.read().decode("utf-8", errors="replace"))
        except TimeoutError:
            return {"error": {"message": "timeout"}}
        except OSError as err:
            # Only the class name: the message could carry the address.
            return {"error": {"message": type(err).__name__}}
        finally:
            connection.close()

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        state: str = "idle",
        timeout: float = 45,
        record: bool = True,
    ) -> Any:
        """Call Kodi, save the answer, return the result (None on an error)."""
        params = params or {}
        started = time.monotonic()
        answer = self._request(method, params, timeout)
        elapsed = round((time.monotonic() - started) * 1000)
        if record:
            self.save(method, params, answer, elapsed, state)
        return answer.get("result")

    def save(
        self, method: str, params: dict[str, Any], answer: dict[str, Any], elapsed: int, state: str
    ) -> None:
        # The scrubbed params are what is saved, so they are also what is hashed.
        clean = self.scrub(params)
        entry = {
            "method": method,
            "params": clean,
            "result": self.scrub(answer.get("result")),
            "error": self.scrub(answer.get("error")),
            "elapsed_ms": elapsed,
            "recorded": datetime.now(LOCAL_TIME).isoformat(timespec="seconds"),
            "state": state,
        }
        path = call_filename(self.folder, method, clean, state)
        path.write_text(json.dumps(entry, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        self.count += 1


MOVIE = [
    "title",
    "year",
    "runtime",
    "rating",
    "art",
    "resume",
    "playcount",
    "file",
    "dateadded",
    "lastplayed",
]
EPISODE = [
    "title",
    "showtitle",
    "season",
    "episode",
    "runtime",
    "rating",
    "art",
    "resume",
    "playcount",
    "file",
    "tvshowid",
    "dateadded",
    "lastplayed",
    "firstaired",
]
TVSHOW = ["title", "year", "rating", "art", "playcount", "episode", "watchedepisodes", "season"]
MUSICVIDEO = ["title", "artist", "album", "year", "runtime", "art", "resume", "playcount", "file"]
ARTIST = ["art", "genre"]
ALBUM = ["title", "artist", "year", "art", "playcount", "rating", "dateadded"]
SONG = ["title", "artist", "album", "duration", "art", "playcount", "file", "track"]
DIRECTORY = [
    "title",
    "art",
    "year",
    "runtime",
    "rating",
    "resume",
    "playcount",
    "file",
    "showtitle",
    "season",
    "episode",
    "artist",
    "album",
    "dateadded",
    "lastplayed",
]
PAGE = {"start": 0, "end": 10}
SEARCH = {
    "movie": ("VideoLibrary.GetMovies", "title", MOVIE),
    "tvshow": ("VideoLibrary.GetTVShows", "title", TVSHOW),
    "episode": ("VideoLibrary.GetEpisodes", "title", EPISODE),
    "musicvideo": ("VideoLibrary.GetMusicVideos", "title", MUSICVIDEO),
    "artist": ("AudioLibrary.GetArtists", "artist", ARTIST),
    "album": ("AudioLibrary.GetAlbums", "album", ALBUM),
    "song": ("AudioLibrary.GetSongs", "title", SONG),
}
PLAYER_PROPERTIES = [
    "audiostreams",
    "cachepercentage",
    "canseek",
    "currentaudiostream",
    "currentsubtitle",
    "currentvideostream",
    "live",
    "percentage",
    "playlistid",
    "position",
    "repeat",
    "shuffled",
    "speed",
    "subtitleenabled",
    "subtitles",
    "time",
    "totaltime",
    "type",
    "videostreams",
]
INFO_LABELS = [
    "VideoPlayer.VideoResolution",
    "VideoPlayer.HdrType",
    "VideoPlayer.VideoCodec",
    "Player.Process(videodecoder)",
    "Player.Process(videofps)",
    "VideoPlayer.AudioCodec",
    "VideoPlayer.AudioChannels",
    "Player.Process(audiodecoder)",
    "System.ScreenResolution",
    "Player.TimeRemaining",
    "Player.FinishTime",
]
INFO_BOOLEANS = ["Player.Caching", "Player.Playing", "Player.Paused", "Player.HasMedia"]
SYSTEM_LABELS = [
    "System.FriendlyName",
    "System.BuildVersion",
    "System.OSVersionInfo",
    "System.ScreenResolution",
]
PLATFORMS = ["System.Platform.Linux", "System.Platform.Android", "System.Platform.Windows"]


def capture_system(kodi: Recorder) -> None:
    """Version, permissions, introspect, settings, add-ons, GUI idle."""
    call = kodi.call
    call("JSONRPC.Ping")
    call("JSONRPC.Version")
    call("JSONRPC.Permission")
    introspect = call("JSONRPC.Introspect", {"getdescriptions": True}, record=False)
    (kodi.folder / "introspect.json").write_text(
        json.dumps(kodi.scrub(introspect), indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    call(
        "Application.GetProperties",
        {"properties": ["name", "version", "volume", "muted", "language"]},
    )
    call(
        "System.GetProperties",
        {"properties": ["canshutdown", "cansuspend", "canhibernate", "canreboot"]},
    )
    call("XBMC.GetInfoLabels", {"labels": SYSTEM_LABELS})
    call("XBMC.GetInfoLabels", {"labels": ["Network.MacAddress"]})
    call("XBMC.GetInfoBooleans", {"booleans": PLATFORMS})
    call("GUI.GetProperties", {"properties": ["currentwindow", "currentcontrol", "fullscreen"]})
    call("XBMC.GetInfoBooleans", {"booleans": INFO_BOOLEANS})
    call("XBMC.GetInfoLabels", {"labels": INFO_LABELS})
    call("Player.GetActivePlayers")
    call("Player.GetProperties", {"playerid": 1, "properties": ["speed"]})
    call("Playlist.GetPlaylists")
    for playlist in (0, 1):
        call("Playlist.GetItems", {"playlistid": playlist, "properties": ["title", "file"]})

    for setting in ("services.deviceuuid", "subtitles.languages"):
        call("Settings.GetSettingValue", {"setting": setting})
    call("Settings.GetSettingValue", {"setting": "no.such.setting"})
    sections = call("Settings.GetSections", {"level": "expert"}) or {}
    for section in sections.get("sections", []):
        call("Settings.GetCategories", {"level": "expert", "section": section["id"]})
    call("Settings.GetSettings", {"level": "expert"})
    call(
        "Settings.GetSettings",
        {"level": "standard", "filter": {"section": "player", "category": "subtitles"}},
    )

    properties = ["name", "version", "enabled", "summary", "thumbnail", "extrainfo"]
    call("Addons.GetAddons", {"properties": properties})
    for content in ("video", "audio", "image", "executable"):
        call("Addons.GetAddons", {"content": content, "enabled": True, "properties": properties})
    for kind in ("xbmc.subtitle.module", "xbmc.python.pluginsource"):
        call("Addons.GetAddons", {"type": kind, "enabled": True, "properties": properties})
    for addon in ("plugin.video.jellyfin", "script.xbmcbackup"):
        call("Addons.GetAddonDetails", {"addonid": addon, "properties": properties})


def capture_search(kodi: Recorder) -> None:
    """Title search per kind, with a match, without one, and with a wrong field name."""
    call = kodi.call
    recent = {"sort": {"method": "title", "order": "ascending"}, "limits": PAGE}
    for kind, (method, field, properties) in SEARCH.items():
        for query in ("the", "zzqxj-no-match"):
            rule: dict[str, Any] = {"field": field, "operator": "contains", "value": query}
            if kind == "episode":
                rule = {"or": [rule, {**rule, "field": "tvshow"}]}
            call(method, {"filter": rule, "properties": properties, **recent})
    call(
        "VideoLibrary.GetMovies",
        {
            "filter": {"field": "title", "operator": "contains", "value": "odyssey"},
            "properties": MOVIE,
            **recent,
        },
    )
    # A field name Kodi does not know, to record how it refuses.
    call(
        "VideoLibrary.GetMovies",
        {"filter": {"field": "name", "operator": "contains", "value": "the"}},
    )


def capture_library(kodi: Recorder) -> None:
    """Library lists, filters and details."""
    capture_search(kodi)
    call = kodi.call
    recent = {"sort": {"method": "title", "order": "ascending"}, "limits": PAGE}
    movies = call("VideoLibrary.GetMovies", {"properties": MOVIE, **recent}) or {}
    shows = call("VideoLibrary.GetTVShows", {"properties": TVSHOW, **recent}) or {}
    call("VideoLibrary.GetMusicVideos", {"properties": MUSICVIDEO, "limits": PAGE})
    sets = call("VideoLibrary.GetMovieSets", {"properties": ["title", "art"], **recent}) or {}
    call("VideoLibrary.GetRecentlyAddedMovies", {"properties": MOVIE, "limits": PAGE})
    call("VideoLibrary.GetRecentlyAddedEpisodes", {"properties": EPISODE, "limits": PAGE})
    call("AudioLibrary.GetRecentlyAddedAlbums", {"properties": ALBUM, "limits": PAGE})
    inprogress = {"field": "inprogress", "operator": "true", "value": ""}
    call("VideoLibrary.GetMovies", {"filter": inprogress, "properties": MOVIE, "limits": PAGE})
    call("VideoLibrary.GetEpisodes", {"filter": inprogress, "properties": EPISODE, "limits": PAGE})
    call("VideoLibrary.GetTVShows", {"filter": inprogress, "properties": TVSHOW, "limits": PAGE})
    for method in ("GetMovies", "GetTVShows", "GetEpisodes"):
        call(f"VideoLibrary.{method}", {"limits": {"start": 0, "end": 1}})
    for method in ("GetAlbums", "GetSongs", "GetArtists"):
        call(f"AudioLibrary.{method}", {"limits": {"start": 0, "end": 1}})

    capture_video_details(kodi, movies, sets, shows)
    capture_music_details(kodi)


def capture_video_details(kodi: Recorder, movies: dict, sets: dict, shows: dict) -> None:
    """Details of one film, set, show, season and episode."""
    call = kodi.call
    detail = [*MOVIE, "plot", "tagline", "genre", "director", "studio", "mpaa", "trailer"]
    detail += ["cast", "streamdetails"]
    if movies.get("movies"):
        movie = movies["movies"][0]["movieid"]
        call("VideoLibrary.GetMovieDetails", {"movieid": movie, "properties": detail})
    call("VideoLibrary.GetMovieDetails", {"movieid": 999999, "properties": ["title"]})
    if sets.get("sets"):
        call(
            "VideoLibrary.GetMovieSetDetails",
            {"setid": sets["sets"][0]["setid"], "movies": {"properties": ["title", "year"]}},
        )
    if shows.get("tvshows"):
        show = shows["tvshows"][0]["tvshowid"]
        call("VideoLibrary.GetTVShowDetails", {"tvshowid": show, "properties": TVSHOW})
        season_properties = ["season", "showtitle", "episode", "watchedepisodes", "art", "tvshowid"]
        seasons = call(
            "VideoLibrary.GetSeasons", {"tvshowid": show, "properties": season_properties}
        )
        episodes = call(
            "VideoLibrary.GetEpisodes", {"tvshowid": show, "properties": EPISODE, "limits": PAGE}
        )
        if seasons and seasons.get("seasons"):
            call(
                "VideoLibrary.GetSeasonDetails",
                {"seasonid": seasons["seasons"][0]["seasonid"], "properties": season_properties},
            )
        if episodes and episodes.get("episodes"):
            episode = episodes["episodes"][0]["episodeid"]
            call(
                "VideoLibrary.GetEpisodeDetails",
                {"episodeid": episode, "properties": [*EPISODE, "plot", "cast", "streamdetails"]},
            )


def capture_music_details(kodi: Recorder) -> None:
    """Artists, albums and songs, and the details of one of each."""
    for method, key, id_key, properties in (
        ("Artist", "artists", "artistid", ARTIST),
        ("Album", "albums", "albumid", ALBUM),
        ("Song", "songs", "songid", SONG),
    ):
        found = kodi.call(f"AudioLibrary.Get{method}s", {"properties": properties, "limits": PAGE})
        if found and found.get(key):
            kodi.call(
                f"AudioLibrary.Get{method}Details",
                {id_key: found[key][0][id_key], "properties": properties},
            )


def list_directory(kodi: Recorder, path: str, *, paged: bool = True, state: str = "idle") -> list:
    """Record one folder and return its entries."""
    params: dict[str, Any] = {"directory": path, "media": "files", "properties": DIRECTORY}
    if paged:
        params["limits"] = {"start": 0, "end": 12}
    result = kodi.call("Files.GetDirectory", params, state=state, timeout=60)
    return (result or {}).get("files") or []


def capture_library_folders(kodi: Recorder) -> None:
    """The videodb, musicdb and library node folders."""
    shows = list_directory(kodi, "videodb://tvshows/titles/")
    list_directory(kodi, "videodb://movies/titles/")
    sets = list_directory(kodi, "videodb://movies/sets/")
    list_directory(kodi, "videodb://musicvideos/titles/")
    for path in ("videodb://", "musicdb://", "library://", "library://music/"):
        list_directory(kodi, path, paged=False)
    for path in ("musicdb://artists/", "musicdb://albums/"):
        found = list_directory(kodi, path)
        entry = next((e for e in found if e.get("id", -1) > 0), None)
        if entry:
            list_directory(kodi, f"{path}{entry['id']}/")
    list_directory(kodi, "musicdb://songs/")
    if shows:
        # A synced show's `file` can be an add-on folder: build the library path from the id.
        path = f"videodb://tvshows/titles/{shows[0]['id']}/"
        seasons = list_directory(kodi, path)
        numbers = [s["season"] for s in seasons if s.get("season", -1) > 0]
        if numbers:
            list_directory(kodi, f"{path}{numbers[0]}/")
    if sets:
        list_directory(kodi, sets[0]["file"])
    capture_library_node(kodi)


def capture_library_node(kodi: Recorder) -> None:
    """The first synced library node and its list of everything."""
    nodes = list_directory(kodi, "library://video/", paged=False)
    for node in nodes:
        if "jellyfinmovies" in node["file"] or "jellyfintvshows" in node["file"]:
            entries = list_directory(kodi, node["file"], paged=False)
            for entry in entries:
                if entry["file"].rstrip("/").endswith("all.xml"):
                    list_directory(kodi, entry["file"])
            break


def capture_addon_folders(kodi: Recorder, other_addon: str, video_library: str | None) -> None:
    """Jellyfin's folders and one other add-on, two levels deep."""
    for entry in list_directory(kodi, JELLYFIN, paged=False):
        # Only browse folders: the other entries run an add-on action when listed.
        if entry["filetype"] == "directory" and "mode=browse" in entry["file"]:
            inner = list_directory(kodi, entry["file"])
            # Home video libraries have one more level: the folder holding the videos.
            if entry["label"] == video_library and inner:
                list_directory(kodi, inner[0]["file"])

    root = list_directory(kodi, f"plugin://{other_addon}/", paged=False)
    folders = [e for e in root if e["filetype"] == "directory"]
    if folders:
        list_directory(kodi, folders[0]["file"])


def capture_browse(kodi: Recorder, other_addon: str, video_library: str | None) -> None:
    """Library folders, add-on folders, sources and backups."""
    capture_library_folders(kodi)
    capture_addon_folders(kodi, other_addon, video_library)
    for media in ("video", "music"):
        kodi.call("Files.GetSources", {"media": media})
    sources = (kodi.call("Files.GetSources", {"media": "video"}) or {}).get("sources") or []
    if sources:
        list_directory(kodi, sources[0]["file"])
    list_directory(kodi, "/storage/backup/", paged=False)
    list_directory(kodi, "videodb://movies/no-such-folder/")


def window_id(kodi: Recorder) -> int:
    result = kodi.call("GUI.GetProperties", {"properties": ["currentwindow"]}, record=False)
    return result["currentwindow"]["id"]


def capture_keyboard(kodi: Recorder) -> str:
    """
    Open the title filter keyboard of the videos window, read it, close it.

    The filter action opens Kodi's "Media filter" dialog with "Title" selected; selecting it
    opens the keyboard. Nothing is typed, and both are closed with Back.
    """
    filter_dialog, keyboard_window = 10152, 10103
    kodi.call(
        "GUI.ActivateWindow",
        {"window": "videos", "parameters": ["videodb://movies/titles/", "return"]},
        record=False,
    )
    time.sleep(3)
    kodi.call("Input.ExecuteAction", {"action": "filter"}, record=False)
    time.sleep(2)
    if window_id(kodi) == filter_dialog:
        kodi.call("Input.Select", record=False)
        time.sleep(2)
    opened = window_id(kodi)
    found = None
    if opened == keyboard_window:
        kodi.call(
            "GUI.GetProperties",
            {"properties": ["currentwindow", "currentcontrol", "fullscreen"]},
            state="keyboard",
        )
        labels = ["Control.GetLabel(310)", "Control.GetLabel(311)", "Control.GetLabel(312)"]
        labels += ["System.CurrentWindow", "System.CurrentControl"]
        found = kodi.call("XBMC.GetInfoLabels", {"labels": labels}, state="keyboard")
        kodi.call(
            "XBMC.GetInfoBooleans",
            {"booleans": ["Window.IsActive(virtualkeyboard)", "Window.IsVisible(10103)"]},
            state="keyboard",
        )
    for _ in range(3):
        if window_id(kodi) not in (keyboard_window, filter_dialog):
            break
        kodi.call("Input.Back", record=False)
        time.sleep(2)
    kodi.call("Input.Home", record=False)
    time.sleep(2)
    return f"keyboard window id {opened}, labels {found}, window afterwards {window_id(kodi)}"


def wait_for_player(kodi: Recorder, tag: str) -> list[str]:
    """Poll Player.Caching right after Player.Open and record its first true and false answers."""
    seen: dict[bool, bool] = {}
    timeline = []
    previous = None
    started = time.monotonic()
    steady = 0
    while time.monotonic() - started < 60:  # noqa: PLR2004
        answer = kodi.call("XBMC.GetInfoBooleans", {"booleans": INFO_BOOLEANS}, record=False)
        players = kodi.call("Player.GetActivePlayers", record=False)
        if answer is None:
            continue
        now = (answer["Player.Caching"], answer["Player.HasMedia"], bool(players))
        if now != previous:
            timeline.append(
                f"{time.monotonic() - started:.1f}s caching={now[0]} hasmedia={now[1]} "
                f"activeplayer={now[2]}"
            )
            previous = now
        caching = answer["Player.Caching"]
        if caching not in seen and (caching or players):
            seen[caching] = True
            state = f"buffering-{tag}" if caching else f"started-{tag}"
            kodi.save(
                "XBMC.GetInfoBooleans",
                {"booleans": INFO_BOOLEANS},
                {"result": answer},
                0,
                state,
            )
            kodi.call("Player.GetActivePlayers", state=state)
        steady = steady + 1 if players and not caching else 0
        if steady > 30:  # noqa: PLR2004
            break
        time.sleep(0.1)
    return timeline


def read_player(kodi: Recorder, playerid: int, state: str) -> dict[str, Any]:
    """Record everything the integration reads while something plays."""
    call = kodi.call
    call("Player.GetActivePlayers", state=state)
    call(
        "Player.GetItem",
        {"playerid": playerid, "properties": [*EPISODE, "album", "artist", "streamdetails"]},
        state=state,
    )
    properties = call(
        "Player.GetProperties",
        {"playerid": playerid, "properties": PLAYER_PROPERTIES},
        state=state,
    )
    call("XBMC.GetInfoLabels", {"labels": INFO_LABELS}, state=state)
    call("XBMC.GetInfoBooleans", {"booleans": INFO_BOOLEANS}, state=state)
    call(
        "GUI.GetProperties",
        {"properties": ["currentwindow", "currentcontrol", "fullscreen"]},
        state=state,
    )
    call(
        "Application.GetProperties",
        {"properties": ["name", "version", "volume", "muted", "language"]},
        state=state,
    )
    call("Player.GetAudioDelay", state=state)
    call("Player.GetViewMode", state=state)
    return properties or {}


def stop(kodi: Recorder, playerid: int, tag: str) -> None:
    kodi.call("Player.Stop", {"playerid": playerid}, state=f"playing-{tag}")
    time.sleep(4)
    kodi.call("Player.GetActivePlayers", state=f"stopped-{tag}")
    kodi.call(
        "GUI.GetProperties",
        {"properties": ["currentwindow", "currentcontrol", "fullscreen"]},
        state=f"stopped-{tag}",
    )


def switch_streams(kodi: Recorder, playerid: int, tag: str, before: dict[str, Any]) -> None:
    """Switch audio and subtitles, read back, and put the first choice back."""

    def current(state: str) -> None:
        kodi.call(
            "Player.GetProperties",
            {"playerid": playerid, "properties": PLAYER_PROPERTIES},
            state=state,
        )

    def send(method: str, params: dict[str, Any], state: str) -> None:
        kodi.call(method, {"playerid": playerid, **params}, state=f"playing-{tag}")
        time.sleep(2)
        current(state)

    audio = (before.get("currentaudiostream") or {}).get("index")
    others = [s["index"] for s in before.get("audiostreams", []) if s["index"] != audio]
    if others:
        send("Player.SetAudioStream", {"stream": others[0]}, f"audio-switched-{tag}")
        send("Player.SetAudioStream", {"stream": audio}, f"audio-restored-{tag}")
    subtitles = before.get("subtitles") or []
    if not subtitles:
        return
    was_on = before.get("subtitleenabled")
    chosen = (before.get("currentsubtitle") or {}).get("index", subtitles[0]["index"])
    send("Player.SetSubtitle", {"subtitle": "off"}, f"subtitles-off-{tag}")
    send("Player.SetSubtitle", {"subtitle": "on"}, f"subtitles-on-{tag}")
    other = [s["index"] for s in subtitles if s["index"] != chosen]
    if other:
        send("Player.SetSubtitle", {"subtitle": other[0], "enable": True}, f"subtitle-other-{tag}")
    send("Player.SetSubtitle", {"subtitle": chosen, "enable": True}, f"subtitle-restored-{tag}")
    if not was_on:
        send("Player.SetSubtitle", {"subtitle": "off"}, f"subtitle-original-{tag}")


def search_subtitles(kodi: Recorder, playerid: int, tag: str) -> str:
    """Search every subtitle add-on and load one result."""
    kind = {"type": "xbmc.subtitle.module"}
    addons = kodi.call("Addons.GetAddons", kind, state=f"playing-{tag}") or {}
    download = None
    notes = []
    for addon in addons.get("addons") or []:
        path = (
            f"plugin://{addon['addonid']}/?action=search&languages=English,Arabic"
            "&preferredlanguage=English"
        )
        result = kodi.call(
            "Files.GetDirectory", {"directory": path}, state=f"playing-{tag}", timeout=15
        )
        files = (result or {}).get("files") or []
        notes.append(f"{addon['addonid']}: {len(files)} results")
        if files and not download:
            download = files[0]["file"]
    if download:
        result = kodi.call(
            "Files.GetDirectory", {"directory": download}, state=f"playing-{tag}", timeout=30
        )
        files = (result or {}).get("files") or []
        notes.append(f"download returned {len(files)} file(s)")
        if files:
            kodi.call(
                "Player.AddSubtitle",
                {"playerid": playerid, "subtitle": files[0]["file"]},
                state=f"playing-{tag}",
            )
            time.sleep(3)
            kodi.call(
                "Player.GetProperties",
                {"playerid": playerid, "properties": PLAYER_PROPERTIES},
                state=f"subtitle-added-{tag}",
            )
    return "; ".join(notes)


def play(kodi: Recorder, item: dict[str, Any], tag: str, notes: list[str]) -> int | None:
    """Open an item and wait until it plays; return the player id."""
    kodi.call("Player.Open", {"item": item}, state="idle")
    notes += [f"{tag} start: {line}" for line in wait_for_player(kodi, tag)]
    players = kodi.call("Player.GetActivePlayers", record=False)
    if not players:
        notes.append(f"{tag}: nothing started playing")
        return None
    time.sleep(5)
    return players[0]["playerid"]


def find_movie(kodi: Recorder, library: str) -> dict[str, Any] | None:
    """Pick an unwatched film without a resume point from one movie library."""
    params = {"directory": "library://video/"}
    nodes = kodi.call("Files.GetDirectory", params, record=False) or {}
    node = next((n for n in nodes.get("files", []) if n["label"] == library), None)
    if not node:
        return None
    films = kodi.call(
        "Files.GetDirectory",
        {"directory": f"{node['file']}all.xml", "properties": ["resume", "playcount", "year"]},
        record=False,
    )
    unwatched = [
        f
        for f in (films or {}).get("files", [])
        if not f.get("playcount") and not (f.get("resume") or {}).get("position")
    ]
    return max(unwatched, key=lambda f: f.get("year", 0), default=None)


def find_addon_video(kodi: Recorder, library: str) -> dict[str, Any] | None:
    """Pick the first playable entry of one Jellyfin home video library."""
    root = kodi.call("Files.GetDirectory", {"directory": JELLYFIN}, record=False) or {}
    folder = next((e for e in root.get("files", []) if e["label"] == library), None)
    path = folder["file"] if folder else None
    for _ in range(3):
        if not path:
            return None
        params = {"directory": path, "properties": ["runtime", "resume"]}
        entries = (kodi.call("Files.GetDirectory", params, record=False) or {}).get("files", [])
        found = next(
            (e for e in entries if e["filetype"] == "file" and "mode=play" in e["file"]), None
        )
        if found:
            return found
        path = next((e["file"] for e in entries if "mode=browse" in e["file"]), None)
    return None


def capture_playback(
    kodi: Recorder, film_library: str | None, video_library: str | None
) -> list[str]:
    """One library film and one add-on video, briefly."""
    if kodi.call("Player.GetActivePlayers", record=False) != []:
        return ["playback skipped: something was already playing (or the box did not answer)"]
    notes: list[str] = []

    film = find_movie(kodi, film_library) if film_library else None
    if film:
        notes.append(f"library film: {film['label']} (movieid {film['id']})")
        playerid = play(kodi, {"movieid": film["id"]}, "film", notes)
        if playerid is not None:
            before = read_player(kodi, playerid, "playing-film")
            kodi.call(
                "Playlist.GetItems",
                {"playlistid": 1, "properties": ["title", "file"]},
                state="playing-film",
            )
            kodi.call("Player.PlayPause", {"playerid": playerid}, state="playing-film")
            time.sleep(2)
            read_player(kodi, playerid, "paused-film")
            kodi.call("Player.PlayPause", {"playerid": playerid}, state="paused-film")
            time.sleep(2)
            # Stay under Kodi's three minutes, so stopping leaves no resume point.
            kodi.call(
                "Player.Seek",
                {"playerid": playerid, "value": {"time": {"minutes": 1, "seconds": 30}}},
                state="playing-film",
            )
            time.sleep(3)
            kodi.call(
                "Player.Seek",
                {"playerid": playerid, "value": {"seconds": -30}},
                state="playing-film",
            )
            time.sleep(3)
            switch_streams(kodi, playerid, "film", before)
            notes.append(f"subtitle search: {search_subtitles(kodi, playerid, 'film')}")
            after = (before.get("currentsubtitle") or {}).get("index")
            if after is not None:
                kodi.call(
                    "Player.SetSubtitle",
                    {
                        "playerid": playerid,
                        "subtitle": after,
                        "enable": bool(before.get("subtitleenabled")),
                    },
                    state="playing-film",
                )
            time.sleep(2)
            stop(kodi, playerid, "film")
    else:
        notes.append("no film played (give --film-library)")

    video = find_addon_video(kodi, video_library) if video_library else None
    if video and kodi.call("Player.GetActivePlayers", record=False) == []:
        notes.append(f"add-on video: {video['label']}")
        playerid = play(kodi, {"file": video["file"]}, "addon", notes)
        if playerid is not None:
            before = read_player(kodi, playerid, "playing-addon")
            switch_streams(kodi, playerid, "addon", before)
            if kodi.call("Player.GetActivePlayers", record=False):
                stop(kodi, playerid, "addon")
            else:
                notes.append("addon item ended by itself")
    else:
        notes.append("no add-on video played (give --video-library)")
    notes.append(f"window afterwards: {window_id(kodi)}")
    return notes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip())
    parser.add_argument("--env", type=Path, default=ROOT / ".env", help="file with the login")
    parser.add_argument("--out", type=Path, default=ROOT / "captures", help="private folder")
    parser.add_argument("--box", default="coreelec", help="name used in the folder name")
    parser.add_argument("--other-addon", default="plugin.video.themoviedb.helper")
    parser.add_argument(
        "--parts",
        nargs="+",
        choices=["system", "library", "browse", "keyboard", "playback"],
        default=["system", "library", "browse"],
        help="keyboard and playback act on the box: ask for them by name",
    )
    parser.add_argument("--film-library", help="movie library to play one film from")
    parser.add_argument("--video-library", help="Jellyfin home video library to browse and play")
    args = parser.parse_args()

    folder = args.out / f"{datetime.now(LOCAL_TIME):%Y-%m-%d}-{args.box}"
    folder.mkdir(parents=True, exist_ok=True)
    kodi = Recorder(load_env(args.env), folder)
    players = kodi.call("Player.GetActivePlayers", record=False)
    if players is None:
        sys.exit("Kodi did not answer (check the login in the .env file)")

    notes = [f"Parts: {', '.join(args.parts)}."]
    if players:
        notes.append("Something was playing: the player and the screen were not touched.")
    for part in args.parts:
        print(f"recording: {part}")
        if part == "system":
            capture_system(kodi)
        elif part == "library":
            capture_library(kodi)
        elif part == "browse":
            capture_browse(kodi, args.other_addon, args.video_library)
            notes.append(f"Add-on folders: plugin.video.jellyfin, {args.other_addon}.")
        elif part == "keyboard" and not players:
            notes.append(capture_keyboard(kodi))
        elif part == "playback":
            notes += capture_playback(kodi, args.film_library, args.video_library)

    notes_file = folder / "notes.md"
    if not notes_file.exists():
        notes_file.write_text("# Recording notes\n", encoding="utf-8")
    stamp = datetime.now(LOCAL_TIME).isoformat(timespec="minutes")
    with notes_file.open("a", encoding="utf-8") as handle:
        handle.write(f"\n## {stamp}\n\n" + "".join(f"- {kodi.scrub(n)}\n" for n in notes))
    print(f"{kodi.count} calls saved in {folder}")


if __name__ == "__main__":
    main()
