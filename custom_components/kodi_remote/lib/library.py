"""Search, browse, details, play, queue, watched and subtitles (contracts C1); no Home Assistant.

Everything is read from Kodi's own JSON-RPC, so it works for any add-on that syncs into the
library or serves a ``plugin://`` folder. Pictures stay Kodi ``image://`` URLs here; the
websocket layer signs them for the browser.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import dataclass
import random
import re
import time
from typing import TYPE_CHECKING, Any, Final
from urllib.parse import quote, unquote

from .exceptions import KodiAuthError, KodiError, KodiRpcError, KodiTimeoutError
from .models import MediaItem, MediaRef, Stream
from .state import _first_art

if TYPE_CHECKING:
    from collections.abc import Callable

    from .client import KodiClient

INVALID_PARAMS: Final = -32602
PLUGIN_TIMEOUT: Final = 30.0
COPY_SECONDS: Final = 60.0
MAX_COPIES: Final = 64
MAX_OFFERED: Final = 2000
#: One folder is fetched up to this many entries (a library of 3,000 songs fits); the real total
#: that Kodi reports is passed on as `kodi_total` when it is larger.
MAX_FOLDER_ITEMS: Final = 5000
MAX_SEARCH_FETCH: Final = 100
EPISODE_BATCH: Final = 50
NEXT_EPISODE_SHOWS: Final = 20
SUBTITLE_ADDON_TYPE: Final = "xbmc.subtitle.module"

SEARCH_KINDS: Final = ("movie", "tvshow", "episode", "musicvideo", "artist", "album", "song")
SORT_FIELDS: Final = (
    "title",
    "year",
    "date_added",
    "rating",
    "last_played",
    "play_count",
    "runtime",
    "random",
)
PLAY_MODES: Final = ("now", "next", "queue")
VIDEO_PLAYLIST: Final = 1
AUDIO_PLAYLIST: Final = 0

_TAGS = re.compile(r"\[/?(?:B|I|UPPERCASE|LOWERCASE|CAPITALIZE|LIGHT|COLOR[^\]]*)\]", re.IGNORECASE)
_BREAKS = re.compile(r"\[CR\]", re.IGNORECASE)
_AUDIO_EXT = frozenset({"mp3", "flac", "m4a", "aac", "ogg", "opus", "wav", "wma", "ape", "dts"})
_PICTURE_EXT = frozenset({"jpg", "jpeg", "png", "gif", "bmp", "webp", "tif", "tiff"})

DIR_PROPS: Final = [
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
ADDON_PROPS: Final = ["name", "version", "enabled", "summary", "thumbnail", "extrainfo"]
COUNT: Final = {"limits": {"start": 0, "end": 1}}
SHOW_PROPS: Final = [
    "title",
    "year",
    "rating",
    "art",
    "playcount",
    "episode",
    "watchedepisodes",
    "season",
]
EPISODE_PROPS: Final = [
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
MOVIE_PROPS: Final = [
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


@dataclass(frozen=True, slots=True)
class Kind:
    """How to list, find and read one library kind."""

    name: str
    id_field: str
    list_method: str
    list_key: str
    properties: list[str]
    field: str | list[str]
    details_method: str
    details_key: str
    detail_properties: list[str]


KINDS: Final = {
    k.name: k
    for k in (
        Kind(
            "movie",
            "movieid",
            "VideoLibrary.GetMovies",
            "movies",
            MOVIE_PROPS,
            "title",
            "VideoLibrary.GetMovieDetails",
            "moviedetails",
            [
                *MOVIE_PROPS,
                "plot",
                "tagline",
                "genre",
                "director",
                "studio",
                "mpaa",
                "trailer",
                "cast",
                "streamdetails",
            ],
        ),
        Kind(
            "tvshow",
            "tvshowid",
            "VideoLibrary.GetTVShows",
            "tvshows",
            SHOW_PROPS,
            "title",
            "VideoLibrary.GetTVShowDetails",
            "tvshowdetails",
            [
                *SHOW_PROPS,
                "dateadded",
                "lastplayed",
                "plot",
                "genre",
                "studio",
                "mpaa",
                "cast",
            ],
        ),
        Kind(
            "episode",
            "episodeid",
            "VideoLibrary.GetEpisodes",
            "episodes",
            EPISODE_PROPS,
            ["title", "tvshow"],
            "VideoLibrary.GetEpisodeDetails",
            "episodedetails",
            [*EPISODE_PROPS, "plot", "cast", "streamdetails"],
        ),
        Kind(
            "musicvideo",
            "musicvideoid",
            "VideoLibrary.GetMusicVideos",
            "musicvideos",
            ["title", "artist", "album", "year", "runtime", "art", "resume", "playcount", "file"],
            "title",
            "VideoLibrary.GetMusicVideoDetails",
            "musicvideodetails",
            [
                "title",
                "artist",
                "album",
                "year",
                "runtime",
                "art",
                "resume",
                "playcount",
                "file",
                "dateadded",
                "lastplayed",
                "plot",
                "genre",
                "director",
                "studio",
                "streamdetails",
            ],
        ),
        Kind(
            "artist",
            "artistid",
            "AudioLibrary.GetArtists",
            "artists",
            ["art", "genre"],
            "artist",
            "AudioLibrary.GetArtistDetails",
            "artistdetails",
            ["art", "genre", "description"],
        ),
        Kind(
            "album",
            "albumid",
            "AudioLibrary.GetAlbums",
            "albums",
            ["title", "artist", "year", "art", "playcount", "rating", "dateadded"],
            "album",
            "AudioLibrary.GetAlbumDetails",
            "albumdetails",
            [
                "title",
                "artist",
                "year",
                "art",
                "playcount",
                "rating",
                "dateadded",
                "genre",
                "description",
            ],
        ),
        Kind(
            "song",
            "songid",
            "AudioLibrary.GetSongs",
            "songs",
            ["title", "artist", "album", "duration", "art", "playcount", "file", "track"],
            "title",
            "AudioLibrary.GetSongDetails",
            "songdetails",
            [
                "title",
                "artist",
                "album",
                "duration",
                "art",
                "playcount",
                "file",
                "track",
                "genre",
                "lastplayed",
            ],
        ),
        Kind(
            "season",
            "seasonid",
            "VideoLibrary.GetSeasons",
            "seasons",
            ["season", "showtitle", "episode", "watchedepisodes", "art", "tvshowid"],
            "title",
            "VideoLibrary.GetSeasonDetails",
            "seasondetails",
            ["season", "showtitle", "episode", "watchedepisodes", "art", "tvshowid", "playcount"],
        ),
        Kind(
            "set",
            "setid",
            "VideoLibrary.GetMovieSets",
            "sets",
            ["title", "art"],
            "title",
            "VideoLibrary.GetMovieSetDetails",
            "setdetails",
            ["title", "art", "plot"],
        ),
    )
}
OPEN_FIELDS: Final = {
    "movie": "movieid",
    "episode": "episodeid",
    "musicvideo": "musicvideoid",
    "song": "songid",
    "album": "albumid",
    "artist": "artistid",
}
AUDIO_KINDS: Final = frozenset({"song", "album", "artist"})
ROOT_FOLDERS: Final = (
    ("Continue watching", "kodi_remote://continue"),
    ("Next episodes", "kodi_remote://next_episodes"),
    ("Recently added movies", "kodi_remote://recent/movie"),
    ("Recently added episodes", "kodi_remote://recent/episode"),
    ("Movies", "videodb://movies/titles/"),
    ("TV shows", "videodb://tvshows/titles/"),
    ("Music videos", "videodb://musicvideos/titles/"),
    ("Music", "musicdb://"),
    ("Library nodes", "library://video/"),
    ("Video add-ons", "kodi_remote://addons/video"),
    ("Music add-ons", "kodi_remote://addons/audio"),
    ("Video sources", "kodi_remote://sources/video"),
    ("Music sources", "kodi_remote://sources/music"),
)
FOLDER_TITLES: Final = {
    **{path: title for title, path in ROOT_FOLDERS},
    "kodi_remote://recent/album": "Recently added albums",
    "kodi_remote://addons/image": "Picture add-ons",
}


class LibraryError(KodiError):
    """A refused command; ``code`` is one of the shared error codes (`not_found`, ...)."""

    def __init__(self, code: str, message: str = "") -> None:
        """Keep the shared error code next to the message."""
        super().__init__(message or code)
        self.code = code


def clean(text: Any) -> str:
    """Kodi's text without its formatting tags (``[B]``, ``[COLOR red]``, ...)."""
    if not isinstance(text, str):
        return ""
    return _TAGS.sub("", _BREAKS.sub(" ", text)).strip()


_OPEN_SCHEMES: Final = frozenset(
    {
        "plugin", "videodb", "musicdb", "library", "kodi_remote",
        "smb", "nfs", "http", "https", "ftp", "ftps", "sftp", "upnp", "dav", "davs", "afp",
    }
)  # fmt: skip
#: Schemes that hold another address (or a file name); they count as what they wrap.
_WRAPPER_SCHEMES: Final = frozenset(
    {"zip", "rar", "archive", "stack", "multipath", "udf", "bluray", "image", "sevenzip", "apk"}
)
_MAX_UNWRAP: Final = 6


def _is_system(text: str, depth: int) -> bool:
    text = unquote(text).strip()
    scheme, sep, rest = text.partition("://")
    if depth > _MAX_UNWRAP or not sep or any(not c.isprintable() for c in text):
        return True  # a file-system path, a relative path, or something odd
    scheme = scheme.casefold()
    if scheme in _OPEN_SCHEMES:
        return False
    if scheme not in _WRAPPER_SCHEMES:
        return True  # special://, file://, anything not on the list
    parts = [rest]
    if scheme == "stack":
        parts = rest.split(" , ")
    elif scheme == "multipath":
        parts = [p for p in rest.split("/") if p]
    return not parts or any(_is_system(p, depth + 1) for p in parts)


def is_system_path(path: str) -> bool:
    """Whether a path or file may reach the box's own file system (administrators only).

    An allow-list: only add-on, library, our own and network-source addresses are open.
    The address is normalised first (spaces, case of the scheme, ``%`` escapes), and wrapper
    schemes (``zip://``, ``stack://``, ...) count as what they wrap.
    """
    return _is_system(path, 0)


def ref_is_system(ref: MediaRef) -> bool:
    """Whether a reference points at the file system, by ``file`` or by ``path``."""
    return any(is_system_path(x) for x in (ref.file, ref.path) if x is not None)


def _number(raw: dict[str, Any], key: str) -> int | None:
    value = raw.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _names(value: Any) -> str | None:
    if isinstance(value, list):
        return ", ".join(str(v) for v in value if v) or None
    return str(value) if value else None


def _extension(file: str) -> str:
    return file.rsplit(".", 1)[-1].lower() if "." in file.rsplit("/", 1)[-1] else ""


def _source(file: str) -> str:
    if file.startswith("plugin://"):
        return file.split("/")[2]
    if file.startswith(("videodb://", "musicdb://", "library://")):
        return "library"
    return "files"


def _art(raw: Any) -> dict[str, str | None]:
    art = raw if isinstance(raw, dict) else {}
    return {
        "poster": _first_art(
            art, "poster", "tvshow.poster", "season.poster", "set.poster", "album.thumb", "thumb"
        ),
        "fanart": _first_art(art, "fanart", "tvshow.fanart", "set.fanart", "album.fanart"),
        "thumb": _first_art(art, "thumb", "poster", "icon"),
        "clearlogo": _first_art(art, "clearlogo", "tvshow.clearlogo", "set.clearlogo"),
    }


def _resume(raw: dict[str, Any]) -> dict[str, float] | None:
    resume = raw.get("resume")
    if isinstance(resume, dict) and resume.get("position"):
        return {"position": float(resume["position"]), "total": float(resume.get("total") or 0)}
    return None


def _positive(value: Any) -> Any:
    return value if isinstance(value, int | float) and value > 0 else None


def _container_path(kind: str, number: int | None, season: int | None, tvshow: Any) -> str | None:
    """Return the folder of a show, season, artist, album or set."""
    if number is None:
        return None
    if kind == "season":
        if isinstance(tvshow, int) and season is not None:
            return f"videodb://tvshows/titles/{tvshow}/{season}/"
        return None
    return {
        "tvshow": f"videodb://tvshows/titles/{number}/",
        "artist": f"musicdb://artists/{number}/",
        "album": f"musicdb://albums/{number}/",
        "set": f"videodb://movies/sets/{number}/",
    }.get(kind)


def library_item(kind: str, raw: dict[str, Any], *, tvshowid: int | None = None) -> MediaItem:
    """Turn one Kodi library entry (a list answer or a folder entry) into a `MediaItem`."""
    spec = KINDS[kind]
    number = _number(raw, spec.id_field)
    if number is None:
        number = _number(raw, "id")
    label = clean(raw.get("label"))
    title = clean(raw.get("title")) or label
    if kind == "artist":
        title = label or clean(raw.get("artist"))
    artist = None if kind == "artist" else _names(raw.get("artist"))
    file = raw.get("file") or None
    if kind in ("tvshow", "season", "artist", "album", "set") or (
        isinstance(file, str) and file.startswith(("http://", "https://"))
    ):
        file = None  # a container plays by id; a media-server address stays hidden (#18)
    season = raw.get("season") if isinstance(raw.get("season"), int) else None
    season = season if season is not None and season >= 0 else None
    episode = _number(raw, "episode") if kind == "episode" else None
    show = clean(raw.get("showtitle")) or None
    year = _positive(raw.get("year"))
    runtime = _positive(raw.get("runtime")) or _positive(raw.get("duration"))
    item = MediaItem(
        kind=kind,
        id=number,
        title=title,
        year=int(year) if year else None,
        runtime=int(runtime) if runtime else None,
        rating=float(raw["rating"]) if _positive(raw.get("rating")) else None,
        art=_art(raw.get("art")),
        resume=_resume(raw),
        watched=raw["playcount"] > 0 if isinstance(raw.get("playcount"), int) else None,
        playable=kind != "set",
        file=file,
        source="library",
        show=show if kind in ("episode", "season") else None,
        season=season if kind in ("episode", "season") else None,
        episode=episode,
        artist=artist,
        album=(clean(raw.get("album")) or None) if kind in ("song", "musicvideo") else None,
    )
    item.path = _container_path(
        kind, number, season, raw.get("tvshowid") if tvshowid is None else tvshowid
    )
    if kind == "season":
        item.title = title if title and not title.isdigit() else f"Season {season}"
    if kind == "album":
        item.album = title
    item.browsable = item.path is not None
    item.subtitle = _subtitle(item)
    return item


def _subtitle(item: MediaItem) -> str | None:
    if item.kind == "episode" and item.season is not None and item.episode is not None:
        return f"S{item.season:02d}E{item.episode:02d}" + (f" · {item.show}" if item.show else "")
    if item.kind in ("movie", "tvshow") and item.year:
        return str(item.year)
    if item.kind in ("song", "album", "musicvideo"):
        return (
            " · ".join(x for x in (item.artist, item.album if item.kind != "album" else None) if x)
            or None
        )
    if item.kind == "season":
        return item.show
    return None


def looks_like_action(raw: dict[str, Any]) -> bool:
    """Whether a ``plugin://`` file entry is an add-on action ("Add server", "Settings", ...).

    Kodi's JSON-RPC does not say. Playable entries come with video or music details (runtime,
    year, play count, ...); action entries carry only a label and pictures. A ``play`` word in
    the address also makes an entry playable. This is a guess from the recording.
    """
    file = str(raw.get("file") or "")
    if raw.get("filetype") != "file" or not file.startswith("plugin://"):
        return False
    if "play" in file.lower().partition("://")[2]:
        return False
    detail_keys = ("runtime", "year", "playcount", "dateadded", "resume", "showtitle", "duration")
    return not any(key in raw for key in detail_keys)


def file_item(raw: dict[str, Any], parent: str | None = None) -> MediaItem:
    """Turn a folder entry or queue entry (library, add-on, source or file) into a `MediaItem`."""
    kind = raw.get("type") if raw.get("type") in KINDS else None
    number = _number(raw, "id")
    if kind is None and number is not None and parent:
        if re.match(r"^videodb://tvshows/titles/\d+/?(\?.*)?$", parent):
            kind = "season"
        elif re.match(r"^videodb://movies/sets/?$", parent):
            kind = "set"
    if kind and (number is not None or _number(raw, KINDS[kind].id_field) is not None):
        tv = None
        if kind == "season" and parent:
            match = re.match(r"^videodb://tvshows/titles/(\d+)/", parent)
            tv = int(match.group(1)) if match else None
        return library_item(kind, raw, tvshowid=tv)
    file = str(raw.get("file") or "")
    label = clean(raw.get("label"))
    title = clean(raw.get("title")) or label
    year = _positive(raw.get("year"))
    base = {
        "title": title,
        "art": _art(raw.get("art")),
        "source": _source(file),
        "year": int(year) if year else None,
    }
    if raw.get("filetype") == "directory":
        return MediaItem(
            kind="folder",
            title=label or title,
            browsable=True,
            path=file,
            art=base["art"],
            source=base["source"],
        )
    runtime = _positive(raw.get("runtime")) or _positive(raw.get("duration"))
    watched = raw["playcount"] > 0 if isinstance(raw.get("playcount"), int) else None
    show = clean(raw.get("showtitle")) or None
    season = (
        raw.get("season") if isinstance(raw.get("season"), int) and raw["season"] >= 0 else None
    )
    episode = _number(raw, "episode")
    if looks_like_action(raw):
        return MediaItem(
            kind="action", title=label or title, art=base["art"], source=base["source"], file=file
        )
    extension = _extension(file)
    media = (
        "audio"
        if extension in _AUDIO_EXT or kind == "song"
        else "picture"
        if extension in _PICTURE_EXT
        else "video"
    )
    item = MediaItem(
        kind=media,
        title=title,
        year=base["year"],
        runtime=int(runtime) if runtime else None,
        rating=float(raw["rating"]) if _positive(raw.get("rating")) else None,
        art=base["art"],
        resume=_resume(raw),
        watched=watched,
        playable=True,
        file=file or None,
        source=base["source"],
        show=show,
        season=season,
        episode=episode if episode is not None and season is not None else None,
        artist=_names(raw.get("artist")),
        album=clean(raw.get("album")) or None,
    )
    item.subtitle = (
        _subtitle(item) if item.season is not None else (str(item.year) if item.year else None)
    )
    return item


def _virtual_folder(title: str, path: str, source: str = "library") -> MediaItem:
    return MediaItem(kind="folder", title=title, browsable=True, path=path, source=source)


def parent_of(path: str) -> str | None:  # noqa: PLR0911
    """Return the folder one level up, or None at a top level."""
    if path.startswith("kodi_remote://"):
        return None
    scheme, sep, rest = path.partition("://")
    if not sep:
        segments = [s for s in path.split("/") if s]
        return "/" + "/".join(segments[:-1]) + "/" if len(segments) > 1 else None
    body, question, _query = rest.partition("?")
    if scheme == "plugin":
        addon, _, tail = body.partition("/")
        segments = [s for s in tail.split("/") if s]
        if question and not segments:
            return f"plugin://{addon}/"
        if not segments:
            return None
        return f"plugin://{addon}/" + "/".join(segments[:-1]) + ("/" if len(segments) > 1 else "")
    segments = [s for s in body.split("/") if s]
    if not segments:
        return None
    return f"{scheme}://" + "/".join(segments[:-1]) + ("/" if len(segments) > 1 else "")


def _folder_title(path: str) -> str:
    if path in FOLDER_TITLES:
        return FOLDER_TITLES[path]
    segments = [s for s in path.partition("?")[0].partition("://")[2].split("/") if s]
    last = unquote(segments[-1]) if segments else ""
    return "" if last.isdigit() else last


# --- the work ---------------------------------------------------------------------------


@dataclass(slots=True)
class Row:
    """One listed item with what sorting needs (Kodi's raw dates and counts)."""

    item: MediaItem
    added: str = ""
    played: str = ""
    count: int = 0


def _row(item: MediaItem, raw: dict[str, Any]) -> Row:
    count = raw.get("playcount")
    return Row(
        item,
        str(raw.get("dateadded") or ""),
        str(raw.get("lastplayed") or ""),
        count if isinstance(count, int) else 0,
    )


def _sort_key(by: str) -> Callable[[Row], Any]:
    return {
        "title": lambda r: r.item.title.casefold(),
        "year": lambda r: r.item.year or 0,
        "date_added": lambda r: r.added,
        "rating": lambda r: r.item.rating or 0.0,
        "last_played": lambda r: r.played,
        "play_count": lambda r: r.count,
        "runtime": lambda r: r.item.runtime or 0,
    }[by]


def _translate(err: KodiRpcError, code: str, message: str) -> KodiError:
    """Kodi's "invalid params" for an id or path that does not exist becomes ``code``."""
    return LibraryError(code, message) if err.rpc_code == INVALID_PARAMS else err


def _search_filter(kind: Kind, query: str) -> dict[str, Any]:
    if isinstance(kind.field, list):
        return {
            "or": [{"field": field, "operator": "contains", "value": query} for field in kind.field]
        }
    return {"field": kind.field, "operator": "contains", "value": query}


def _starts_first(items: list[MediaItem], query: str) -> list[MediaItem]:
    needle = query.casefold()
    return sorted(
        items, key=lambda i: (not i.title.casefold().startswith(needle), i.title.casefold())
    )


async def active_player(client: KodiClient) -> dict[str, Any] | None:
    """Return the active player (video first), or None when nothing plays."""
    players = await client.call("Player.GetActivePlayers")
    if not isinstance(players, list) or not players:
        return None
    return next((p for p in players if p.get("type") == "video"), players[0])


@dataclass(slots=True)
class Copy:
    """One folder kept for 60 s; ``seed`` keeps a random order the same from page to page."""

    at: float
    title: str
    rows: list[Row]
    seed: int
    kodi_total: int


class Library:
    """Everything of C1 that reads or plays Kodi's media, for one box."""

    def __init__(self, client: KodiClient, *, clock: Callable[[], float] = time.monotonic) -> None:
        """Keep the client; the 60 s folder copies start empty."""
        self.client = client
        self._clock = clock
        self._copies: OrderedDict[str, Copy] = OrderedDict()
        #: Download addresses that a recent subtitle search returned; only these may be loaded.
        self._offered: OrderedDict[str, None] = OrderedDict()

    # --- search ------------------------------------------------------------------------

    async def search(self, query: str, kinds: list[str] | None, limit: int) -> dict[str, Any]:
        """Search the library; every requested kind is in the answer, empty when nothing matched."""
        wanted = [k for k in SEARCH_KINDS if kinds is None or k in kinds]
        fetch = min(limit * 5, MAX_SEARCH_FETCH)
        calls = [
            (
                KINDS[k].list_method,
                {
                    "filter": _search_filter(KINDS[k], query),
                    "properties": KINDS[k].properties,
                    "sort": {"method": "title", "order": "ascending"},
                    "limits": {"start": 0, "end": fetch},
                },
            )
            for k in wanted
        ]
        answers = await self.client.batch(calls)
        results: dict[str, list[dict[str, Any]]] = {}
        totals: dict[str, int] = {}
        for name, answer in zip(wanted, answers, strict=True):
            spec = KINDS[name]
            raws = (answer or {}).get(spec.list_key) or []
            items = _starts_first([library_item(name, r) for r in raws], query)[:limit]
            results[name] = items  # type: ignore[assignment]
            totals[name] = int(((answer or {}).get("limits") or {}).get("total", len(raws)))
        return {"query": query, "results": results, "totals": totals}

    # --- browse ------------------------------------------------------------------------

    async def browse(
        self,
        path: str | None,
        *,
        start: int = 0,
        limit: int = 100,
        sort: dict[str, str] | None = None,
        filter_: dict[str, Any] | None = None,
        refresh: bool = False,
    ) -> dict[str, Any]:
        """List one folder: from the 60 s copy, sorted, filtered and paged."""
        kodi_total = 0
        if path is None:
            rows = [Row(i) for i in await self.root()]
            title, parent, seed = "", None, 0
        else:
            copy = await self._folder(path, refresh=refresh)
            title, rows, seed, kodi_total = copy.title, copy.rows, copy.seed, copy.kodi_total
            parent = parent_of(path)
        rows = self._filtered(rows, filter_ or {})
        if sort:
            if sort["by"] == "random":
                rows = random.Random(seed).sample(rows, len(rows))  # noqa: S311
            else:
                rows = sorted(rows, key=_sort_key(sort["by"]), reverse=sort.get("order") == "desc")
        answer = {
            "path": path,
            "title": title,
            "parent": parent,
            "items": [r.item for r in rows[start : start + limit]],
            "start": start,
            "total": len(rows),
        }
        if kodi_total > MAX_FOLDER_ITEMS:
            answer["kodi_total"] = kodi_total  # the folder was cut at MAX_FOLDER_ITEMS
        return answer

    @staticmethod
    def _filtered(rows: list[Row], rule: dict[str, Any]) -> list[Row]:
        text = str(rule.get("text") or "").strip().casefold()
        if text:
            rows = [r for r in rows if text in r.item.title.casefold()]
        watched = rule.get("watched")
        if watched is not None:
            rows = [
                r
                for r in rows
                if r.item.watched is watched or (r.item.watched is None and r.item.browsable)
            ]
        return rows

    async def _folder(self, path: str, *, refresh: bool) -> Copy:
        now = self._clock()
        cached = self._copies.get(path)
        if cached and not refresh and now - cached.at < COPY_SECONDS:
            self._copies.move_to_end(path)
            return cached
        total = 0
        if path.startswith("kodi_remote://"):
            title, rows = await self._virtual(path)
        else:
            title = await self._title(path)
            rows, total = await self._directory(path)
        seed = random.getrandbits(32)
        copy = Copy(self._clock(), title, rows, seed, total)
        self._copies[path] = copy
        self._copies.move_to_end(path)
        while len(self._copies) > MAX_COPIES:
            self._copies.popitem(last=False)
        return copy

    async def _title(self, path: str) -> str:
        match = re.match(r"^plugin://([^/?]+)/?$", path)
        if match:
            try:
                answer = await self.client.call(
                    "Addons.GetAddonDetails",
                    {"addonid": match.group(1), "properties": ADDON_PROPS},
                )
            except KodiError:
                return match.group(1)
            return clean((answer or {}).get("addon", {}).get("name")) or match.group(1)
        return _folder_title(path)

    async def _directory(self, path: str) -> tuple[list[Row], int]:
        try:
            answer = await self.client.call(
                "Files.GetDirectory",
                {
                    "directory": path,
                    "media": "files",
                    "properties": DIR_PROPS,
                    "limits": {"start": 0, "end": MAX_FOLDER_ITEMS},
                },
                timeout=PLUGIN_TIMEOUT if path.startswith("plugin://") else None,
            )
        except KodiRpcError as err:
            raise _translate(err, "not_found", f"Kodi has no folder {path}") from err
        files = (answer or {}).get("files") or []
        total = int(((answer or {}).get("limits") or {}).get("total", len(files)))
        return [_row(file_item(raw, path), raw) for raw in files], total

    # --- the root and our own paths ----------------------------------------------------

    async def root(self) -> list[MediaItem]:
        """List the fixed folders; empty ones are left out."""
        answers = await self.client.batch(
            [
                ("VideoLibrary.GetMovies", COUNT),
                ("VideoLibrary.GetTVShows", COUNT),
                ("VideoLibrary.GetEpisodes", COUNT),
                ("VideoLibrary.GetMusicVideos", COUNT),
                ("AudioLibrary.GetArtists", COUNT),
                *self._addon_calls(),
                ("Files.GetSources", {"media": "video"}),
                ("Files.GetSources", {"media": "music"}),
            ],
            return_exceptions=True,
        )

        def total(answer: Any) -> int:
            if isinstance(answer, KodiError):
                return 0
            return int(((answer or {}).get("limits") or {}).get("total", 0))

        movies, shows, episodes, videos, _artists, a_video, a_audio, s_video, s_music = answers
        present = {
            "kodi_remote://continue": total(movies) + total(episodes),
            "kodi_remote://next_episodes": total(shows),
            "kodi_remote://recent/movie": total(movies),
            "kodi_remote://recent/episode": total(episodes),
            "videodb://movies/titles/": total(movies),
            "videodb://tvshows/titles/": total(shows),
            "videodb://musicvideos/titles/": total(videos),
            "kodi_remote://addons/video": len(_plugins(a_video)),
            "kodi_remote://addons/audio": len(_plugins(a_audio)),
            "kodi_remote://sources/video": len(_sources(s_video)),
            "kodi_remote://sources/music": len(_sources(s_music)),
        }
        return [
            _virtual_folder(title, path) for title, path in ROOT_FOLDERS if present.get(path, 1)
        ]

    @staticmethod
    def _addon_calls() -> list[tuple[str, dict[str, Any]]]:
        return [
            ("Addons.GetAddons", {"content": c, "enabled": True, "properties": ADDON_PROPS})
            for c in ("video", "audio")
        ]

    async def _virtual(self, path: str) -> tuple[str, list[Row]]:
        parts = path.removeprefix("kodi_remote://").strip("/").split("/")
        title = FOLDER_TITLES.get(path.rstrip("/"), "")
        match parts:
            case ["continue"]:
                return title, await self._continue()
            case ["next_episodes"]:
                return title, await self._next_episodes()
            case ["recent", ("movie" | "episode" | "album") as kind]:
                return title, await self._recent(kind)
            case ["addons", ("video" | "audio" | "image") as content]:
                return title, await self._addons(content)
            case ["sources", ("video" | "music") as media]:
                return title, await self._sources(media)
        raise LibraryError("not_found", f"no such list: {path}")

    async def _continue(self) -> list[Row]:
        movies, episodes = await self.client.batch(
            [
                (
                    KINDS[k].list_method,
                    {
                        "filter": {"field": "inprogress", "operator": "true", "value": ""},
                        "properties": KINDS[k].properties,
                        "limits": {"start": 0, "end": 100},
                    },
                )
                for k in ("movie", "episode")
            ]
        )
        rows = [_row(library_item("movie", r), r) for r in (movies or {}).get("movies") or []] + [
            _row(library_item("episode", r), r) for r in (episodes or {}).get("episodes") or []
        ]
        return sorted(rows, key=_sort_key("last_played"), reverse=True)

    async def _next_episodes(self) -> list[Row]:
        shows = await self.client.call(
            "VideoLibrary.GetTVShows",
            {
                "filter": {"field": "inprogress", "operator": "true", "value": ""},
                "properties": [*SHOW_PROPS, "lastplayed"],
                "sort": {"method": "lastplayed", "order": "descending"},
                "limits": {"start": 0, "end": NEXT_EPISODE_SHOWS},
            },
        )
        ids = [s["tvshowid"] for s in (shows or {}).get("tvshows") or [] if "tvshowid" in s]
        answers = await self.client.batch(
            [
                (
                    "VideoLibrary.GetEpisodes",
                    {
                        "tvshowid": show,
                        "filter": {"field": "playcount", "operator": "is", "value": "0"},
                        "properties": EPISODE_PROPS,
                        "sort": {"method": "episode", "order": "ascending"},
                        "limits": {"start": 0, "end": 1},
                    },
                )
                for show in ids
            ]
        )
        return [
            _row(library_item("episode", r), r)
            for answer in answers
            for r in (answer or {}).get("episodes") or []
        ]

    async def _recent(self, kind: str) -> list[Row]:
        spec = KINDS[kind]
        method = spec.list_method.replace("Get", "GetRecentlyAdded", 1)
        answer = await self.client.call(
            method, {"properties": spec.properties, "limits": {"start": 0, "end": 100}}
        )
        return [_row(library_item(kind, r), r) for r in (answer or {}).get(spec.list_key) or []]

    async def _addons(self, content: str) -> list[Row]:
        answer = await self.client.call(
            "Addons.GetAddons", {"content": content, "enabled": True, "properties": ADDON_PROPS}
        )
        rows = []
        for addon in _plugins(answer):
            thumb = addon.get("thumbnail")
            rows.append(
                Row(
                    MediaItem(
                        kind="addon",
                        title=clean(addon.get("name")) or addon["addonid"],
                        subtitle=clean(addon.get("summary")) or None,
                        art={
                            "thumb": _first_art({"thumb": thumb}, "thumb"),
                            "poster": _first_art({"thumb": thumb}, "thumb"),
                        },
                        browsable=True,
                        path=f"plugin://{addon['addonid']}/",
                        source=addon["addonid"],
                    )
                )
            )
        return rows

    async def _sources(self, media: str) -> list[Row]:
        answer = await self.client.call("Files.GetSources", {"media": media})
        return [
            Row(
                MediaItem(
                    kind="folder",
                    title=clean(s.get("label")),
                    browsable=True,
                    path=s["file"],
                    source="files",
                )
            )
            for s in _sources(answer)
        ]

    # --- one item ----------------------------------------------------------------------

    async def item(self, ref: MediaRef) -> MediaItem:
        """Details of one item (the detail fields of C2 filled)."""
        if ref.path is not None:
            return MediaItem(
                kind="folder",
                title=_folder_title(ref.path) or ref.path,
                browsable=True,
                path=ref.path,
                source=_source(ref.path),
            )
        if ref.file is not None:
            return await self._file_details(ref.file)
        kind = str(ref.kind)
        spec = KINDS[kind]
        params: dict[str, Any] = {spec.id_field: ref.id, "properties": spec.detail_properties}
        if kind == "set":
            params["movies"] = {"properties": ["title", "year"]}
        try:
            answer = await self.client.call(spec.details_method, params)
        except KodiRpcError as err:
            raise _translate(err, "not_found", f"no {kind} {ref.id}") from err
        raw = (answer or {}).get(spec.details_key)
        if not isinstance(raw, dict):
            raise LibraryError("not_found", f"no {kind} {ref.id}")
        return _with_details(library_item(kind, raw), raw)

    async def _file_details(self, file: str) -> MediaItem:
        try:
            answer = await self.client.call(
                "Files.GetFileDetails",
                {"file": file, "media": "files", "properties": DIR_PROPS},
            )
        except KodiRpcError as err:
            raise _translate(err, "not_found", "Kodi has no details for this file") from err
        raw = (answer or {}).get("filedetails")
        if not isinstance(raw, dict):
            raise LibraryError("not_found", "Kodi has no details for this file")
        return file_item(raw)

    # --- play --------------------------------------------------------------------------

    async def play(self, ref: MediaRef, mode: str, resume: bool | None) -> dict[str, int]:
        """Play now, next or at the end of the queue; answers `{"playlist", "position"}`."""
        items, playlist = await self._playable(ref, all_of=mode != "now")
        try:
            position = await self._send(items, playlist, mode, resume)
        except KodiRpcError as err:
            if ref.file is None and ref.path is None:
                await self.item(ref)  # not_found when the id is unknown; else Kodi's own error
                raise
            raise _translate(err, "not_playable", "Kodi cannot open this") from err
        return {"playlist": playlist, "position": position}

    async def _send(
        self, items: list[dict[str, Any]], playlist: int, mode: str, resume: bool | None
    ) -> int:
        """Open or queue the items; return the position of the first one."""
        active = None if mode == "now" else await self._active_playlist()
        if active is None:
            params: dict[str, Any] = {"item": items[0]}
            if resume is not None:
                params["options"] = {"resume": resume}
            await self.client.call("Player.Open", params)
            calls = [("Playlist.Add", {"playlistid": playlist, "item": i}) for i in items[1:]]
            first = 0
        elif mode == "next" and active[0] == playlist:
            first = active[1] + 1
            calls = [
                ("Playlist.Insert", {"playlistid": playlist, "position": first + n, "item": i})
                for n, i in enumerate(items)
            ]
        else:
            first = await self._queue_length(playlist)
            calls = [("Playlist.Add", {"playlistid": playlist, "item": i}) for i in items]
        await self.client.batch(calls)
        return first

    async def _active_playlist(self) -> tuple[int, int] | None:
        player = await active_player(self.client)
        if player is None:
            return None
        props = await self.client.call(
            "Player.GetProperties",
            {"playerid": player["playerid"], "properties": ["playlistid", "position"]},
        )
        return int(props.get("playlistid", VIDEO_PLAYLIST)), int(props.get("position", 0))

    async def _queue_length(self, playlist: int) -> int:
        answer = await self.client.call(
            "Playlist.GetItems", {"playlistid": playlist, "limits": {"start": 0, "end": 1}}
        )
        return int(((answer or {}).get("limits") or {}).get("total", 0))

    async def _playable(self, ref: MediaRef, *, all_of: bool) -> tuple[list[dict[str, Any]], int]:
        """Return the ``item`` parameters Kodi takes and the playlist they go to."""
        if ref.file is not None:
            audio = _extension(ref.file) in _AUDIO_EXT
            return [{"file": ref.file}], AUDIO_PLAYLIST if audio else VIDEO_PLAYLIST
        if ref.path is not None:
            return (
                [{"directory": ref.path}],
                AUDIO_PLAYLIST if ref.path.startswith("musicdb://") else VIDEO_PLAYLIST,
            )
        kind, number = str(ref.kind), int(ref.id or 0)
        if kind == "set":
            return [{"directory": f"videodb://movies/sets/{number}/"}], VIDEO_PLAYLIST
        if kind in ("tvshow", "season"):
            episodes = await self._episodes_of(kind, number, all_of=all_of)
            return [{"episodeid": e} for e in episodes], VIDEO_PLAYLIST
        return [{OPEN_FIELDS[kind]: number}], (
            AUDIO_PLAYLIST if kind in AUDIO_KINDS else VIDEO_PLAYLIST
        )

    async def _season_of(self, season_id: int) -> tuple[int, int]:
        try:
            answer = await self.client.call(
                "VideoLibrary.GetSeasonDetails",
                {"seasonid": season_id, "properties": ["season", "tvshowid"]},
            )
        except KodiRpcError as err:
            raise _translate(err, "not_found", f"no season {season_id}") from err
        raw = (answer or {}).get("seasondetails") or {}
        return int(raw["tvshowid"]), int(raw["season"])

    async def _episodes_of(self, kind: str, number: int, *, all_of: bool) -> list[int]:
        """Return the episodes of a show or season: all in order, or the next unwatched one."""
        show, season = (number, None) if kind == "tvshow" else await self._season_of(number)
        params: dict[str, Any] = {
            "tvshowid": show,
            "properties": ["season", "episode", "playcount"],
            "sort": {"method": "episode", "order": "ascending"},
        }
        if season is not None:
            params["season"] = season
        answer = await self.client.call("VideoLibrary.GetEpisodes", params)
        # Sort here too: the order of Kodi's "episode" sort across seasons is not relied on.
        found = sorted(
            (answer or {}).get("episodes") or [], key=lambda e: (e["season"], e["episode"])
        )
        if not all_of:
            unwatched = [e for e in found if e.get("playcount", 0) == 0]
            specials_last = sorted(unwatched, key=lambda e: e["season"] == 0)
            found = (specials_last or found)[:1]
        if not found:
            raise LibraryError("not_found", f"no episodes for {kind} {number}")
        return [e["episodeid"] for e in found]

    # --- queue and watched -------------------------------------------------------------

    async def queue(self) -> dict[str, Any]:
        """Return the queue of the active player, else the video queue."""
        player = await active_player(self.client)
        playlist, position = VIDEO_PLAYLIST, None
        if player is not None:
            props = await self.client.call(
                "Player.GetProperties",
                {"playerid": player["playerid"], "properties": ["playlistid", "position"]},
            )
            playlist = int(props.get("playlistid", VIDEO_PLAYLIST))
            position = int(props["position"]) if props.get("position", -1) >= 0 else None
        answer = await self.client.call(
            "Playlist.GetItems", {"playlistid": playlist, "properties": DIR_PROPS}
        )
        items = [file_item(raw) for raw in (answer or {}).get("items") or []]
        return {"playlist": playlist, "position": position, "items": items}

    async def set_watched(self, ref: MediaRef, *, watched: bool) -> MediaItem:
        """Mark a library item (or all episodes of a show or season) watched or not."""
        if ref.kind is None:
            raise LibraryError("not_supported", "only library items can be marked")
        kind, number = ref.kind, int(ref.id or 0)
        if kind not in ("movie", "episode", "musicvideo", "tvshow", "season"):
            raise LibraryError("not_supported", f"a {kind} has no watched state")
        await self.item(ref)  # not_found for an unknown id, before anything is written
        playcount = 1 if watched else 0
        if kind in ("movie", "episode", "musicvideo"):
            field = KINDS[kind].id_field
            method = {
                "movie": "VideoLibrary.SetMovieDetails",
                "episode": "VideoLibrary.SetEpisodeDetails",
                "musicvideo": "VideoLibrary.SetMusicVideoDetails",
            }[kind]
            await self.client.call(
                method,
                {field: number, "playcount": playcount, "resume": {"position": 0, "total": 0}},
            )
        else:
            show, season = (number, None) if kind == "tvshow" else await self._season_of(number)
            params: dict[str, Any] = {"tvshowid": show, "properties": []}
            if season is not None:
                params["season"] = season
            answer = await self.client.call("VideoLibrary.GetEpisodes", params)
            ids = [e["episodeid"] for e in (answer or {}).get("episodes") or []]
            for at in range(0, len(ids), EPISODE_BATCH):
                await self.client.batch(
                    [
                        (
                            "VideoLibrary.SetEpisodeDetails",
                            {
                                "episodeid": e,
                                "playcount": playcount,
                                "resume": {"position": 0, "total": 0},
                            },
                        )
                        for e in ids[at : at + EPISODE_BATCH]
                    ]
                )
        self._copies.clear()  # the cached folders show the old state
        return await self.item(ref)

    # --- subtitles ---------------------------------------------------------------------

    async def subtitle_addons(self) -> list[dict[str, Any]]:
        """Installed, enabled subtitle add-ons (`addonid`, `name`)."""
        answer = await self.client.call(
            "Addons.GetAddons",
            {"type": SUBTITLE_ADDON_TYPE, "enabled": True, "properties": ADDON_PROPS},
        )
        return [
            {"addonid": a["addonid"], "name": clean(a.get("name")) or a["addonid"]}
            for a in (answer or {}).get("addons") or []
        ]

    async def _video_player(self) -> int:
        player = await active_player(self.client)
        if player is None or player.get("type") != "video":
            raise LibraryError("no_player", "no video is playing")
        return int(player["playerid"])

    async def default_languages(self) -> list[str]:
        """Kodi's setting `subtitles.languages`, English when it gives none."""
        try:
            answer = await self.client.call(
                "Settings.GetSettingValue", {"setting": "subtitles.languages"}
            )
        except KodiError:
            return ["English"]
        value = (answer or {}).get("value")
        names = [v for v in value if isinstance(v, str) and v] if isinstance(value, list) else []
        return names or ["English"]

    async def subtitles_search(
        self,
        languages: list[str] | None,
        addons: list[str] | None,
        timeout: float,  # noqa: ASYNC109
    ) -> dict[str, Any]:
        """Search the subtitle add-ons for the playing video, all at once."""
        await self._video_player()
        installed = await self.subtitle_addons()
        if not installed:
            raise LibraryError("not_supported", "no subtitle add-on is installed")
        if addons is not None:
            known = {a["addonid"] for a in installed}
            if missing := [a for a in addons if a not in known]:
                raise LibraryError("not_found", f"add-on not installed: {missing[0]}")
            installed = [a for a in installed if a["addonid"] in addons]
        names = languages or await self.default_languages()
        url = (
            "?action=search&languages="
            + ",".join(quote(n, safe="") for n in names)
            + "&preferredlanguage="
            + quote(names[0], safe="")
        )
        outcomes = await asyncio.gather(*(self._search_addon(a, url, timeout) for a in installed))
        order = {n.casefold(): i for i, n in enumerate(names)}
        results = [r for outcome in outcomes for r in outcome[1]]
        results.sort(key=lambda r: (order.get(r["language"].casefold(), len(order)), -r["rating"]))
        for result in results:
            self._offered[result["download"]] = None
            self._offered.move_to_end(result["download"])
        while len(self._offered) > MAX_OFFERED:
            self._offered.popitem(last=False)
        return {"results": results, "addons": [outcome[0] for outcome in outcomes]}

    async def _search_addon(
        self,
        addon: dict[str, Any],
        url: str,
        timeout: float,  # noqa: ASYNC109
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        status: dict[str, Any] = {
            "addon": addon["addonid"],
            "addon_name": addon["name"],
            "status": "ok",
            "count": 0,
            "elapsed_ms": 0,
        }
        started = time.monotonic()
        found: list[dict[str, Any]] = []
        try:
            answer = await self.client.call(
                "Files.GetDirectory",
                {"directory": f"plugin://{addon['addonid']}/{url}"},
                timeout=timeout,
            )
            found = [
                _subtitle_result(addon, raw)
                for raw in (answer or {}).get("files") or []
                if raw.get("filetype") == "file"
            ]
        except KodiTimeoutError:
            status["status"] = "timeout"
        except KodiAuthError:
            raise
        except KodiRpcError as err:
            if err.rpc_code != INVALID_PARAMS:  # an add-on with nothing to list answers this
                status.update(status="error", message=err.message)
        except KodiError as err:
            status.update(status="error", message=err.message)
        if status["status"] == "ok" and not found:
            status["status"] = "empty"
        status["count"] = len(found)
        status["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        return status, found

    async def subtitles_load(self, download: str) -> dict[str, Any]:
        """Download one result, load it into the player and switch to it."""
        if "\x00" in download or any(not c.isprintable() for c in download):
            raise LibraryError("invalid_format", "download is not an address")
        player = await self._video_player()
        installed = await self.subtitle_addons()
        if not any(download.startswith(f"plugin://{a['addonid']}/") for a in installed):
            raise LibraryError("invalid_format", "download is not from a subtitle add-on")
        if download not in self._offered:
            raise LibraryError("invalid_format", "download was not offered by a subtitle search")
        try:
            answer = await self.client.call(
                "Files.GetDirectory", {"directory": download}, timeout=PLUGIN_TIMEOUT
            )
        except KodiRpcError as err:
            raise LibraryError("download_failed", f"the add-on failed: {err.message}") from err
        files = [f for f in (answer or {}).get("files") or [] if f.get("filetype") == "file"]
        if not files or not files[0].get("file"):
            raise LibraryError("download_failed", "the add-on returned no file")
        path = str(files[0]["file"])
        await self.client.call("Player.AddSubtitle", {"playerid": player, "subtitle": path})
        props = await self.client.call(
            "Player.GetProperties", {"playerid": player, "properties": ["subtitles"]}
        )
        indexes = [int(s["index"]) for s in (props or {}).get("subtitles") or []]
        index = max(indexes) if indexes else 0
        await self.client.call(
            "Player.SetSubtitle", {"playerid": player, "subtitle": index, "enable": True}
        )
        return {"subtitle": index, "path": path}


# --- small helpers ----------------------------------------------------------------------


def _plugins(answer: Any) -> list[dict[str, Any]]:
    if isinstance(answer, KodiError):
        return []
    return [
        a
        for a in (answer or {}).get("addons") or []
        if a.get("type") == "xbmc.python.pluginsource" and a.get("enabled", True)
    ]


def _sources(answer: Any) -> list[dict[str, Any]]:
    if isinstance(answer, KodiError):
        return []
    return [
        s
        for s in (answer or {}).get("sources") or []
        if s.get("file") and not str(s["file"]).startswith("addons://")
    ]


def _subtitle_result(addon: dict[str, Any], raw: dict[str, Any]) -> dict[str, Any]:
    art = raw.get("art") if isinstance(raw.get("art"), dict) else {}

    def piece(key: str) -> str:
        url = str(art.get(key) or "")
        return unquote(url[len("image://") :]).strip("/") if url.startswith("image://") else ""

    rating = piece("icon")
    label = clean(raw.get("label"))
    return {
        "addon": addon["addonid"],
        "addon_name": addon["name"],
        "language": label,
        "language_code": piece("thumb") or None,
        "rating": min(max(int(float(rating)), 0), 5) if re.fullmatch(r"\d+(\.\d+)?", rating) else 0,
        "label": label,
        "download": raw.get("file", ""),
    }


def _stream(index: int, raw: dict[str, Any], *, audio: bool) -> Stream:
    return Stream(
        index=index,
        language=raw.get("language") or None,
        codec=(raw.get("codec") or None) if audio else None,
        channels=(raw.get("channels") or None) if audio else None,
    )


def _with_details(item: MediaItem, raw: dict[str, Any]) -> MediaItem:
    """Fill the detail fields of C2 from a ``Get<Kind>Details`` answer."""
    item.plot = clean(raw.get("plot") or raw.get("description")) or None
    item.tagline = clean(raw.get("tagline")) or None
    item.genres = [str(g) for g in raw.get("genre") or []]
    item.directors = [str(d) for d in raw.get("director") or []]
    item.studios = [str(s) for s in raw.get("studio") or []]
    item.mpaa = raw.get("mpaa") or None
    item.trailer = raw.get("trailer") or None
    item.date_added = raw.get("dateadded") or None
    item.last_played = raw.get("lastplayed") or None
    item.cast = [
        {
            "name": clean(c.get("name")),
            "role": clean(c.get("role")) or None,
            "thumb": _first_art({"t": c.get("thumbnail")}, "t"),
        }
        for c in raw.get("cast") or []
        if isinstance(c, dict)
    ]
    details = raw.get("streamdetails")
    if isinstance(details, dict):
        item.streams = {
            "video": [
                {
                    "codec": v.get("codec") or None,
                    "width": v.get("width") or None,
                    "height": v.get("height") or None,
                    "hdr": v.get("hdrtype") or None,
                    "aspect": v.get("aspect") or None,
                }
                for v in details.get("video") or []
            ],
            "audio": [_stream(i, a, audio=True) for i, a in enumerate(details.get("audio") or [])],
            "subtitle": [
                _stream(i, s, audio=False) for i, s in enumerate(details.get("subtitle") or [])
            ],
        }
    if item.kind in ("tvshow", "season"):
        item.episodes = raw.get("episode") if isinstance(raw.get("episode"), int) else None
        watched = raw.get("watchedepisodes")
        item.watched_episodes = watched if isinstance(watched, int) else None
    return item
