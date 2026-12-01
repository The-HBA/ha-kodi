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


LEVELS = ("basic", "standard", "advanced", "expert")
#: Guess: the category that holds the settings whose id starts with the key (the recording
#: lists categories and settings but not which belongs where); the key itself when absent.
CATEGORY_OF_PREFIX = {
    "lookandfeel": "skin",
    "locale": "regional",
    "videolibrary": "video",
    "myvideos": "video",
    "musiclibrary": "music",
    "musicfiles": "music",
    "videoscreen": "display",
    "winsystem": "display",
    "audiooutput": "audio",
    "dvds": "discs",
    "bluray": "discs",
    "disc": "discs",
    "audiocds": "discs",
    "slideshow": "pictures",
    "accessibility": "language",
    "pvrclient": "pvrmanager",
    "services": "general",
    "source": "library",
    "debug": "logging",
    "eventlog": "logging",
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
        """The recorded answer when the call was recorded, else the expert list, narrowed.

        Guess: Kodi's answer does not say which category a setting sits in, so a filtered call
        that was not recorded is answered from `CATEGORY_OF_PREFIX` (the first part of the id).
        """
        recorded = self.store.exact("Settings.GetSettings", params, self.states())
        entry = recorded or self.store.exact(
            "Settings.GetSettings", {"level": "expert"}, self.states()
        )
        entry = entry or self.store.default("Settings.GetSettings", self.states())
        if not entry:
            raise failed()
        result = self.entry_result(entry)
        if not recorded:
            rank = LEVELS.index(params.get("level", "standard"))
            wanted = (params.get("filter") or {}).get("category")
            result["settings"] = [
                s
                for s in result.get("settings", [])
                if LEVELS.index(s["level"]) <= rank
                and (wanted is None or self.category_of(s["id"]) == wanted)
            ]
        for setting in result.get("settings", []):
            if setting["id"] in self.settings:
                setting["value"] = self.settings[setting["id"]]
        return result

    @staticmethod
    def category_of(setting_id: str) -> str:
        prefix = setting_id.partition(".")[0]
        return CATEGORY_OF_PREFIX.get(prefix, prefix)

    # --- add-ons -----------------------------------------------------------------------

    def addon_pool(self) -> dict[str, dict[str, Any]]:
        """Every add-on of the recording (the fullest answer of each), plus the test's own."""
        pool: dict[str, dict[str, Any]] = {}
        found = self.store.pool(["Addons.GetAddons", "Addons.GetAddonDetails"], "addons")
        found += self.store.pool(["Addons.GetAddonDetails"], "addon")
        for addon in [*found, *self.extra_addons]:
            if len(addon) >= len(pool.get(addon["addonid"], {})):
                pool[addon["addonid"]] = copy(addon)
        for addon_id, enabled in self.addon_enabled.items():
            if addon_id in pool:
                pool[addon_id]["enabled"] = enabled
        return pool

    @staticmethod
    def _provides(addon: dict[str, Any]) -> list[str]:
        for info in addon.get("extrainfo") or ():
            if info.get("key") == "provides":
                return str(info["value"]).split()
        return []

    @rpc("Addons.GetAddons")
    def get_addons(self, params: dict[str, Any]) -> Any:
        """Recorded answers when the call was recorded; else (when it asks for properties) the pool.

        Guess: `broken` is false and `installed` true for every recorded add-on.
        """
        recorded = self.store.exact("Addons.GetAddons", params, self.states())
        if recorded:
            result = self.entry_result(recorded)
            for addon in result.get("addons", []):
                if addon["addonid"] in self.addon_enabled and "enabled" in addon:
                    addon["enabled"] = self.addon_enabled[addon["addonid"]]
            return result
        if "properties" not in params:  # the older rule: the method's recorded default
            entry = self.store.default("Addons.GetAddons", self.states())
            if not entry:
                raise failed()
            return self.entry_result(entry)
        found = list(self.addon_pool().values())
        if params.get("type", "unknown") != "unknown":
            found = [a for a in found if a.get("type") == params["type"]]
        content = params.get("content", "unknown")
        if content != "unknown":
            found = [a for a in found if content in self._provides(a)]
        if params.get("enabled", "all") != "all":
            found = [a for a in found if a.get("enabled") is params["enabled"]]
        if params.get("installed", True) is not False and params.get("installed") != "all":
            found = [a for a in found if a.get("installed", True)]
        found.sort(key=lambda a: a["addonid"])
        total = len(found)
        limits = params.get("limits") or {}
        found = found[limits.get("start", 0) : limits.get("end", total)]
        shown = [self.addon_details(a, params.get("properties", [])) for a in found]
        return {"addons": shown, "limits": {"start": 0, "end": len(shown), "total": total}}

    @staticmethod
    def addon_details(addon: dict[str, Any], properties: list[str]) -> dict[str, Any]:
        base = {"addonid": addon["addonid"], "type": addon.get("type", "")}
        extra = {"broken": False, "installed": True}
        return {
            **base,
            **{p: addon.get(p, extra.get(p)) for p in properties if p in addon or p in extra},
        }

    @rpc("Addons.GetAddonDetails")
    def get_addon_details(self, params: dict[str, Any]) -> Any:
        recorded = self.store.exact("Addons.GetAddonDetails", params, self.states())
        if recorded and recorded.result:
            addon = recorded.result["addon"]
            if addon["addonid"] in self.addon_enabled:
                addon["enabled"] = self.addon_enabled[addon["addonid"]]
            return copy(recorded.result)
        addon = self.addon_pool().get(params["addonid"])
        if addon is None:
            raise invalid_params()
        return {"addon": self.addon_details(addon, params.get("properties", []))}

    @rpc("Addons.SetAddonEnabled")
    def set_addon_enabled(self, params: dict[str, Any]) -> str:
        """Guess: enabling changes only the flag; Kodi also starts or stops services."""
        pool = self.addon_pool()
        if params["addonid"] not in pool:
            raise invalid_params()
        enabled = params["enabled"]
        now = pool[params["addonid"]].get("enabled", False)
        self.addon_enabled[params["addonid"]] = (not now) if enabled == "toggle" else enabled
        return "OK"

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
