"""The media player of a Kodi box: states, transport, volume, play, browse and search."""

from __future__ import annotations

from datetime import datetime
import hashlib
from http import HTTPStatus
import re
from typing import TYPE_CHECKING, Any, Final

from homeassistant.components import media_source
from homeassistant.components.media_player import (
    BrowseMedia,
    MediaClass,
    MediaPlayerEnqueue,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
    RepeatMode,
    SearchMedia,
    SearchMediaQuery,
    async_process_play_media_url,
)
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN
from .entity import KodiEntity, refusal
from .image_view import _load, signed_picture_url
from .lib.library import MAX_FOLDER_ITEMS, is_system_path
from .lib.models import MEDIA_REF_KINDS, MediaItem, MediaRef

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from . import KodiConfigEntry
    from .coordinator import KodiCoordinator
    from .lib.models import PlayerState

PARALLEL_UPDATES = 0  # a slow subtitle search must not hold back a pause

FEATURES: Final = (
    MediaPlayerEntityFeature.TURN_ON
    | MediaPlayerEntityFeature.TURN_OFF
    | MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.STOP
    | MediaPlayerEntityFeature.PREVIOUS_TRACK
    | MediaPlayerEntityFeature.NEXT_TRACK
    | MediaPlayerEntityFeature.SEEK
    | MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_STEP
    | MediaPlayerEntityFeature.VOLUME_MUTE
    | MediaPlayerEntityFeature.SHUFFLE_SET
    | MediaPlayerEntityFeature.REPEAT_SET
    | MediaPlayerEntityFeature.PLAY_MEDIA
    | MediaPlayerEntityFeature.BROWSE_MEDIA
    | MediaPlayerEntityFeature.SEARCH_MEDIA
    | MediaPlayerEntityFeature.MEDIA_ENQUEUE
    | MediaPlayerEntityFeature.CLEAR_PLAYLIST
)
STATES: Final = {
    "idle": MediaPlayerState.IDLE,
    "playing": MediaPlayerState.PLAYING,
    "paused": MediaPlayerState.PAUSED,
    "buffering": MediaPlayerState.BUFFERING,
}
REPEAT_TO_KODI: Final = {RepeatMode.OFF: "off", RepeatMode.ALL: "all", RepeatMode.ONE: "one"}
KODI_TO_REPEAT: Final = {"off": RepeatMode.OFF, "all": RepeatMode.ALL, "one": RepeatMode.ONE}
#: `enqueue` of Home Assistant -> `mode` of `kodi_remote/play`.
ENQUEUE_MODES: Final = {
    None: "now",
    MediaPlayerEnqueue.PLAY: "now",
    MediaPlayerEnqueue.REPLACE: "now",
    MediaPlayerEnqueue.NEXT: "next",
    MediaPlayerEnqueue.ADD: "queue",
}
CONTENT_TYPES: Final = {
    "movie": MediaType.MOVIE,
    "episode": MediaType.TVSHOW,
    "song": MediaType.MUSIC,
    "musicvideo": MediaType.VIDEO,
}
#: `media_content_type` values of `play_media` that carry a database id.
ID_TYPES: Final = {
    **{kind: kind for kind in MEDIA_REF_KINDS if kind != "set"},
    "track": "song",
}
FILE_TYPES: Final = frozenset({"file", "url", "video", "music", "directory"})
ROOT_ID: Final = "kodi_remote://"
MEDIA_CLASSES: Final = {
    "movie": MediaClass.MOVIE,
    "tvshow": MediaClass.TV_SHOW,
    "season": MediaClass.SEASON,
    "episode": MediaClass.EPISODE,
    "musicvideo": MediaClass.VIDEO,
    "video": MediaClass.VIDEO,
    "artist": MediaClass.ARTIST,
    "album": MediaClass.ALBUM,
    "song": MediaClass.TRACK,
    "audio": MediaClass.MUSIC,
    "picture": MediaClass.IMAGE,
    "genre": MediaClass.GENRE,
}
#: `media_filter_classes` of a Home Assistant search -> kinds of `kodi_remote/search`.
CLASS_KINDS: Final = {
    MediaClass.MOVIE: "movie",
    MediaClass.TV_SHOW: "tvshow",
    MediaClass.EPISODE: "episode",
    MediaClass.VIDEO: "musicvideo",
    MediaClass.ARTIST: "artist",
    MediaClass.ALBUM: "album",
    MediaClass.TRACK: "song",
}
SEARCH_LIMIT: Final = 20
MAX_QUERY: Final = 100
DB_ID: Final = re.compile(r"[0-9]{1,10}")


def play_ref(media_type: Any, media_id: Any) -> MediaRef:
    """Return the `MediaRef` of a `play_media` call, or raise `invalid_format`."""
    kind = str(media_type).strip().casefold() if isinstance(media_type, str) else ""
    if not isinstance(media_id, str) or not media_id:
        raise refusal("invalid_format", "media_content_id is a text")
    try:
        if kind in ID_TYPES:
            if not DB_ID.fullmatch(media_id):
                raise refusal("invalid_format", f"{kind} needs a database id")
            return MediaRef(kind=ID_TYPES[kind], id=int(media_id))
        if kind == "directory":
            return MediaRef(path=media_id)
        if kind in FILE_TYPES:
            return MediaRef(file=media_id)
    except ValueError as err:
        raise refusal("invalid_format", str(err)) from err
    raise refusal("invalid_format", f"cannot play media of type {media_type}")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KodiConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the media player of one box."""
    async_add_entities([KodiMediaPlayer(hass.data[DOMAIN][entry.entry_id], entry)])


class KodiMediaPlayer(KodiEntity, MediaPlayerEntity):
    """The player of one Kodi box."""

    _attr_name = None
    _attr_supported_features = FEATURES
    _attr_app_name = "Kodi"

    def __init__(self, coordinator: KodiCoordinator, entry: ConfigEntry) -> None:
        """Create the player."""
        super().__init__(coordinator, entry, "player")

    # --- state -------------------------------------------------------------------------

    @property
    def _player(self) -> PlayerState:
        return self.coordinator.data.player

    @property
    def _item(self) -> MediaItem | None:
        player = self._player
        return player.item if player.state in STATES and player.state != "idle" else None

    @property
    def state(self) -> MediaPlayerState:
        """`off` while Kodi cannot be reached, else what the player does."""
        if not self.coordinator.data.available:
            return MediaPlayerState.OFF
        return STATES.get(self._player.state, MediaPlayerState.IDLE)

    @property
    def volume_level(self) -> float | None:
        """Kodi's volume as 0..1."""
        data = self.coordinator.data
        return data.volume["level"] / 100 if data.available else None

    @property
    def is_volume_muted(self) -> bool | None:
        """Whether Kodi is muted."""
        data = self.coordinator.data
        return bool(data.volume["muted"]) if data.available else None

    @property
    def shuffle(self) -> bool | None:
        """Whether the queue is shuffled."""
        return self._player.shuffle if self._item else None

    @property
    def repeat(self) -> RepeatMode | None:
        """The repeat mode."""
        return KODI_TO_REPEAT.get(self._player.repeat) if self._item else None

    @property
    def media_content_id(self) -> str | None:
        """The database id of a library item. Files are left out: they can hold addresses."""
        item = self._item
        return str(item.id) if item and item.id is not None else None

    @property
    def media_content_type(self) -> str | None:
        """`movie`, `tvshow` (episodes), `music` or `video`."""
        item = self._item
        if item is None:
            return None
        if item.kind in CONTENT_TYPES:
            return CONTENT_TYPES[item.kind]
        kind = (self._player.player or {}).get("type")
        return {"audio": MediaType.MUSIC, "picture": MediaType.IMAGE}.get(kind, MediaType.VIDEO)

    @property
    def media_title(self) -> str | None:
        """The title of what plays."""
        return self._item.title if self._item else None

    @property
    def media_series_title(self) -> str | None:
        """The show of an episode."""
        return self._item.show if self._item else None

    @property
    def media_season(self) -> str | None:
        """The season of an episode."""
        item = self._item
        return str(item.season) if item and item.season is not None else None

    @property
    def media_episode(self) -> str | None:
        """The episode number."""
        item = self._item
        return str(item.episode) if item and item.episode is not None else None

    @property
    def media_artist(self) -> str | None:
        """The artist of a song or music video."""
        return self._item.artist if self._item else None

    @property
    def media_album_name(self) -> str | None:
        """The album of a song."""
        return self._item.album if self._item else None

    @property
    def media_duration(self) -> int | None:
        """Length in seconds."""
        duration = self._player.duration
        return int(duration) if self._item and duration else None

    @property
    def media_position(self) -> int | None:
        """Where the player was at `media_position_updated_at`."""
        return int(self._player.position) if self._item else None

    @property
    def media_position_updated_at(self) -> datetime | None:
        """When `media_position` was read."""
        stamp = self._player.updated_at
        return datetime.fromisoformat(stamp) if self._item and stamp else None

    def _kodi_picture(self) -> str | None:
        item = self._item
        if item is None:
            return None
        art = item.art
        return art.get("poster") or art.get("thumb") or art.get("fanart")

    @property
    def media_image_url(self) -> str | None:
        """The signed picture proxy path of the poster (it serves only what it signed)."""
        url = self._kodi_picture()
        return signed_picture_url(self.hass, self.entry.entry_id, url) if url else None

    @property
    def media_image_hash(self) -> str | None:
        """Stable while the picture is: the signed path changes, the Kodi URL does not."""
        url = self._kodi_picture()
        return hashlib.sha256(url.encode()).hexdigest()[:16] if url else None

    async def async_get_media_image(self) -> tuple[bytes | None, str | None]:
        """Fetch the picture of what plays through the box's cache (not a signed URL)."""
        url = self._kodi_picture()
        if url is None:
            return None, None
        self.coordinator.register_picture(url)
        picture = await _load(self.coordinator, url)
        if self.coordinator.auth_failed:
            self.coordinator.auth_failed = False
            self.entry.async_start_reauth(self.hass)
        if isinstance(picture, HTTPStatus):
            return None, None
        return picture.body, picture.content_type

    # --- transport ---------------------------------------------------------------------

    async def async_media_play(self) -> None:
        """Resume (speed 1 is the same however often it is sent)."""
        await self.control("speed", 1)

    async def async_media_pause(self) -> None:
        """Pause (speed 0)."""
        await self.control("speed", 0)

    async def async_media_stop(self) -> None:
        """Stop."""
        await self.control("stop")

    async def async_media_next_track(self) -> None:
        """Next item of the queue."""
        await self.control("next")

    async def async_media_previous_track(self) -> None:
        """Previous item of the queue."""
        await self.control("previous")

    async def async_media_seek(self, position: float) -> None:
        """Seek to a position in seconds."""
        await self.control("seek", {"position": position})

    async def async_set_volume_level(self, volume: float) -> None:
        """Set the volume from 0..1."""
        await self.control("volume_set", round(volume * 100))

    async def async_volume_up(self) -> None:
        """One step up."""
        await self.control("volume_up")

    async def async_volume_down(self) -> None:
        """One step down."""
        await self.control("volume_down")

    async def async_mute_volume(self, mute: bool) -> None:
        """Mute or unmute."""
        await self.control("mute", mute)

    async def async_set_shuffle(self, shuffle: bool) -> None:
        """Shuffle the queue of the player."""
        await self.control("shuffle", shuffle)

    async def async_set_repeat(self, repeat: RepeatMode) -> None:
        """Set the repeat mode."""
        await self.control("repeat", REPEAT_TO_KODI[repeat])

    async def async_clear_playlist(self) -> None:
        """Empty the queue of the active player, else the video queue."""
        await self.control("queue_clear")

    # --- play --------------------------------------------------------------------------

    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs: Any
    ) -> None:
        """Play a library item by id, or a file, URL or folder; `enqueue` picks where it goes."""
        enqueue = kwargs.get("enqueue")
        if enqueue not in ENQUEUE_MODES:
            raise refusal("invalid_format", f"unknown enqueue: {enqueue}")
        if isinstance(media_id, str) and media_source.is_media_source_id(media_id):
            media_type = MediaType.URL
            try:
                resolved = await media_source.async_resolve_media(
                    self.hass, media_id, self.entity_id
                )
            except media_source.MediaSourceError as err:
                raise HomeAssistantError(str(err)) from err
            media_id = async_process_play_media_url(self.hass, resolved.url)
        ref = play_ref(media_type, media_id)
        await self.check_ref(ref)
        async with self.guard():
            await self.library.play(ref, ENQUEUE_MODES[enqueue], None)

    # --- browse and search -------------------------------------------------------------

    def _thumbnail(self, item: MediaItem) -> str | None:
        art = item.art
        url = art.get("poster") or art.get("thumb") or art.get("fanart")
        return signed_picture_url(self.hass, self.entry.entry_id, url) if url else None

    def _child(self, item: MediaItem) -> BrowseMedia:
        """One entry of a folder or a search: a Kodi path to open, or something to play."""
        media_class = MEDIA_CLASSES.get(item.kind, MediaClass.DIRECTORY)
        if item.browsable and item.path:
            # A folder is played as a whole by its path (all of it, in order).
            return BrowseMedia(
                media_class=media_class if item.id is not None else MediaClass.DIRECTORY,
                media_content_id=item.path,
                media_content_type="directory",
                title=item.title,
                can_play=item.playable and not item.path.startswith(ROOT_ID),
                can_expand=True,
                thumbnail=self._thumbnail(item),
            )
        if item.id is not None and item.kind in ID_TYPES:
            ident, kind = str(item.id), item.kind
        elif item.playable and item.file:
            ident, kind = item.file, "file"
        else:  # an add-on action, or something Kodi cannot play
            return BrowseMedia(
                media_class=MediaClass.DIRECTORY,
                media_content_id=item.file or item.title,
                media_content_type="action",
                title=item.title,
                can_play=False,
                can_expand=False,
                thumbnail=self._thumbnail(item),
            )
        return BrowseMedia(
            media_class=media_class,
            media_content_id=ident,
            media_content_type=kind,
            title=item.title,
            can_play=True,
            can_expand=False,
            thumbnail=self._thumbnail(item),
        )

    async def async_browse_media(
        self,
        media_content_type: MediaType | str | None = None,  # noqa: ARG002
        media_content_id: str | None = None,
    ) -> BrowseMedia:
        """Browse by Kodi path; the file system is for administrators (as `kodi_remote/browse`)."""
        path = None if media_content_id in (None, "", ROOT_ID) else media_content_id
        if path is not None:
            if not isinstance(path, str):
                raise refusal("invalid_format", "media_content_id is a text")
            await self.check_system(system=is_system_path(path))
        async with self.guard(kick=False):
            answer = await self.library.browse(path, start=0, limit=MAX_FOLDER_ITEMS)
        children = [self._child(item) for item in answer["items"]]
        return BrowseMedia(
            media_class=MediaClass.DIRECTORY,
            media_content_id=path or ROOT_ID,
            media_content_type="directory",
            title=answer["title"] or self.entry.title,
            can_play=False,
            can_expand=True,
            children=children,
            not_shown=max(answer["total"] - len(children), 0),
            can_search=path is None,
            search_media_classes=list(CLASS_KINDS) if path is None else None,
        )

    async def async_search_media(self, query: SearchMediaQuery) -> SearchMedia:
        """Search the library by title (`kodi_remote/search`)."""
        text = query.search_query.strip() if isinstance(query.search_query, str) else ""
        if not text or len(text) > MAX_QUERY:
            raise refusal("invalid_format", f"a search text has 1 to {MAX_QUERY} characters")
        kinds = None
        if query.media_filter_classes:
            kinds = [k for c, k in CLASS_KINDS.items() if c in query.media_filter_classes]
            if not kinds:
                return SearchMedia(result=[])
        async with self.guard(kick=False):
            answer = await self.library.search(text, kinds, SEARCH_LIMIT)
        found = [self._child(i) for items in answer["results"].values() for i in items]
        return SearchMedia(result=found)
