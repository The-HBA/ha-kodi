"""Library lists, details, folders and settings, answered from the recording."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .core import Core, RpcError, failed, invalid_params, rpc
from .store import copy, project, search

if TYPE_CHECKING:
    from collections.abc import Sequence

# kind -> (id field, [(method, key of the answer)])
SOURCES: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "movie": (
        "movieid",
        [
            ("VideoLibrary.GetMovies", "movies"),
            ("VideoLibrary.GetRecentlyAddedMovies", "movies"),
            ("VideoLibrary.GetMovieDetails", "moviedetails"),
        ],
    ),
    "tvshow": (
        "tvshowid",
        [
            ("VideoLibrary.GetTVShows", "tvshows"),
            ("VideoLibrary.GetTVShowDetails", "tvshowdetails"),
        ],
    ),
    "season": (
        "seasonid",
        [
            ("VideoLibrary.GetSeasons", "seasons"),
            ("VideoLibrary.GetSeasonDetails", "seasondetails"),
        ],
    ),
    "episode": (
        "episodeid",
        [
            ("VideoLibrary.GetEpisodes", "episodes"),
            ("VideoLibrary.GetRecentlyAddedEpisodes", "episodes"),
            ("VideoLibrary.GetEpisodeDetails", "episodedetails"),
        ],
    ),
    "musicvideo": ("musicvideoid", [("VideoLibrary.GetMusicVideos", "musicvideos")]),
    "set": (
        "setid",
        [("VideoLibrary.GetMovieSets", "sets"), ("VideoLibrary.GetMovieSetDetails", "setdetails")],
    ),
    "artist": (
        "artistid",
        [
            ("AudioLibrary.GetArtists", "artists"),
            ("AudioLibrary.GetArtistDetails", "artistdetails"),
        ],
    ),
    "album": (
        "albumid",
        [
            ("AudioLibrary.GetAlbums", "albums"),
            ("AudioLibrary.GetRecentlyAddedAlbums", "albums"),
            ("AudioLibrary.GetAlbumDetails", "albumdetails"),
        ],
    ),
    "song": (
        "songid",
        [("AudioLibrary.GetSongs", "songs"), ("AudioLibrary.GetSongDetails", "songdetails")],
    ),
}
LISTS = {
    method: kind
    for kind, (_, srcs) in SOURCES.items()
    for method, _key in srcs
    if "Details" not in method
}
DETAILS = {
    method: (kind, key)
    for kind, (_, srcs) in SOURCES.items()
    for method, key in srcs
    if "Details" in method
}


class LibraryMixin(Core):
    """Library, folder and settings answers."""

    def states(self) -> Sequence[str]:
        """The recorded states that look like the box's present state."""
        player = self.player
        if not player:
            return ["idle"]
        base = "buffering" if self.caching else player.status
        return [f"{base}-{player.flavour}", f"playing-{player.flavour}", "idle"]

    def library_items(self, kind: str) -> list[dict[str, Any]]:
        """Every recorded item of one kind, as Kodi lists them (with `id`, `type`, `label`)."""
        id_field, sources = SOURCES[kind]
        found = [i for r in self.store.results("Player.GetItem") for i in [r["item"]]]
        found = [i for i in found if i.get("type") == kind]
        for method, key in sources:
            found += self.store.pool([method], key)
        merged: dict[Any, dict[str, Any]] = {}
        for item in found:
            number = item.get(id_field, item.get("id"))
            if number is None:
                continue
            entry = merged.setdefault(number, {"id": number, "type": kind})
            for key, value in item.items():
                entry.setdefault(key, copy(value))
            entry.setdefault("label", item.get("title", ""))
        for number, entry in merged.items():
            entry.update(copy(self.edits.get((kind, number), {})))
        return list(merged.values())

    @rpc(
        "VideoLibrary.SetMovieDetails",
        "VideoLibrary.SetEpisodeDetails",
        "VideoLibrary.SetMusicVideoDetails",
    )
    def set_video_details(self, params: dict[str, Any]) -> str:
        """Keep the changes (play count, resume point) so later reads show them.

        Guess: real Kodi also updates `lastplayed` and the show's counts; this does not.
        """
        for kind, (id_field, _sources) in SOURCES.items():
            if id_field in params and kind in ("movie", "episode", "musicvideo"):
                if not self.find_item(kind, params[id_field]):
                    raise self.unknown_id(f"VideoLibrary.Set{kind.title()}Details")
                changes = {k: v for k, v in params.items() if k != id_field}
                self.edits.setdefault((kind, params[id_field]), {}).update(copy(changes))
                return "OK"
        raise invalid_params()

    def apply_edits(self, kind: str, item: dict[str, Any]) -> None:
        """Show what `VideoLibrary.Set*Details` changed on an item of a recorded answer."""
        number = item.get(SOURCES[kind][0], item.get("id"))
        item.update(copy(self.edits.get((kind, number), {})))

    def find_item(self, kind: str, number: int) -> dict[str, Any] | None:
        return next((i for i in self.library_items(kind) if i["id"] == number), None)

    # --- lists and details -------------------------------------------------------------

    def list_answer(self, method: str, params: dict[str, Any]) -> Any:
        """A library list: the recorded answer when the call was recorded, else a search."""
        recorded = self.store.exact(method, params, self.states())
        if recorded:
            result = self.entry_result(recorded)
            kind, key = LISTS[method], next(k for m, k in SOURCES[LISTS[method]][1] if m == method)
            for item in result.get(key, []):
                self.apply_edits(kind, item)
            return result
        kind = LISTS[method]
        key = next(k for m, k in SOURCES[kind][1] if m == method)
        pool = [
            {**i, "label": i.get("label") or i.get("title", "")} for i in self.library_items(kind)
        ]
        if method.endswith(("Episodes", "Movies", "Albums")) and "Recently" in method:
            pool.reverse()
        if not pool:  # Kodi answers an empty library with no key and a zero total
            return {"limits": {"start": 0, "end": 0, "total": 0}}
        items, limits = search(pool, params, params.get("properties", []))
        return {key: items, "limits": limits}

    def detail_answer(self, method: str, params: dict[str, Any]) -> Any:
        recorded = self.store.exact(method, params, self.states())
        if recorded:
            result = self.entry_result(recorded)
            kind, key = DETAILS[method]
            if isinstance(result, dict) and isinstance(result.get(key), dict):
                self.apply_edits(kind, result[key])
            return result
        kind, key = DETAILS[method]
        id_field = SOURCES[kind][0]
        item = self.find_item(kind, params.get(id_field, -1))
        if not item:
            raise self.unknown_id(method)
        return {key: project(item, params.get("properties", []))}

    @staticmethod
    def entry_result(entry: Any) -> Any:
        if entry.error:
            raise RpcError(
                entry.error.get("code", -32000), entry.error["message"], entry.error.get("data")
            )
        return copy(entry.result)

    def unknown_id(self, method: str) -> RpcError:
        """The error Kodi gave for an unknown id, when one was recorded."""
        recorded = self.store.error_of(method)
        if recorded:
            return RpcError(recorded["code"], recorded["message"], recorded.get("data"))
        return invalid_params()

    # --- folders -----------------------------------------------------------------------

    def directory_answer(self, params: dict[str, Any]) -> Any:
        recorded = self.store.exact("Files.GetDirectory", params, self.states())
        entry = recorded or self.store.with_param(
            "Files.GetDirectory", "directory", params["directory"], self.states()
        )
        if not entry:
            raise invalid_params()
        result = self.entry_result(entry)
        limits = params.get("limits")
        if not recorded and limits and isinstance(result, dict) and "files" in result:
            start, end = limits.get("start", 0), limits.get("end", len(result["files"]))
            result["files"] = result["files"][start:end]
            result["limits"] = {
                **result["limits"],
                "start": start,
                "end": start + len(result["files"]),
            }
        return result

    def file_details(self, params: dict[str, Any]) -> Any:
        files = [
            f
            for r in self.store.results("Files.GetDirectory")
            for f in r.get("files", [])
            if f["file"] == params["file"]
        ]
        if not files:
            raise invalid_params()
        return {"filedetails": copy(files[0])}

    # --- settings ----------------------------------------------------------------------

    def setting(self, name: str) -> dict[str, Any] | None:
        found = [
            s for s in self.store.pool(["Settings.GetSettings"], "settings") if s["id"] == name
        ]
        if not found:
            return None
        setting = copy(found[0])
        if name in self.settings:
            setting["value"] = self.settings[name]
        return setting

    def settings_answer(self, params: dict[str, Any]) -> Any:
        entry = self.store.exact("Settings.GetSettings", params, self.states())
        entry = entry or self.store.default("Settings.GetSettings", self.states())
        if not entry:
            raise failed()
        result = self.entry_result(entry)
        for setting in result.get("settings", []):
            if setting["id"] in self.settings:
                setting["value"] = self.settings[setting["id"]]
        return result

    def setting_value(self, params: dict[str, Any]) -> Any:
        setting = self.setting(params["setting"])
        if not setting:
            raise invalid_params()
        return {"value": setting["value"]}

    def set_setting(self, params: dict[str, Any]) -> bool:
        if not self.setting(params["setting"]):
            raise invalid_params()
        self.settings[params["setting"]] = params["value"]
        return True

    def reset_setting(self, params: dict[str, Any]) -> str:
        setting = self.setting(params["setting"])
        if not setting:
            raise invalid_params()
        self.settings[params["setting"]] = setting["default"]
        return "OK"
