"""Data shapes of docs/contracts.md (C2); ``to_dict`` gives the contract JSON."""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from typing import Any, Self


def _plain(value: Any) -> Any:
    """Turn nested models, lists and dicts into plain JSON values."""
    if hasattr(value, "to_dict"):
        return value.to_dict()
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return value


class _Model:
    """Dataclass mixin: every field is always present in the JSON, unknown ones are ignored."""

    def to_dict(self) -> dict[str, Any]:
        return {f.name: _plain(getattr(self, f.name)) for f in fields(self)}  # type: ignore[arg-type]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        names = {f.name for f in fields(cls)}  # type: ignore[arg-type]
        return cls(**{k: v for k, v in data.items() if k in names})


MEDIA_REF_KINDS = frozenset(
    {"movie", "tvshow", "season", "episode", "musicvideo", "artist", "album", "song", "set"}
)


MAX_REF_TEXT = 2048


@dataclass(frozen=True, slots=True)
class MediaRef:
    """What a card sends to point at something: a library item, a file or a folder."""

    kind: str | None = None
    id: int | None = None
    file: str | None = None
    path: str | None = None

    def __post_init__(self) -> None:
        """Accept exactly one form."""
        for text in (self.file, self.path):
            if text is not None and (
                not isinstance(text, str) or not text or len(text) > MAX_REF_TEXT
            ):
                raise ValueError(f"file and path are texts of 1 to {MAX_REF_TEXT} characters")
        if self.id is not None and (
            not isinstance(self.id, int) or isinstance(self.id, bool) or self.id < 0
        ):
            raise ValueError("id is a whole number from 0")
        by_id = self.kind is not None or self.id is not None
        if by_id and (self.kind not in MEDIA_REF_KINDS or not isinstance(self.id, int)):
            raise ValueError("a library reference needs a known kind and an integer id")
        if [by_id, self.file is not None, self.path is not None].count(True) != 1:
            raise ValueError("exactly one of kind+id, file or path")

    def to_dict(self) -> dict[str, Any]:
        """Return the contract JSON."""
        if self.file is not None:
            return {"file": self.file}
        if self.path is not None:
            return {"path": self.path}
        return {"kind": self.kind, "id": self.id}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        """Build from contract JSON."""
        return cls(
            kind=data.get("kind"), id=data.get("id"), file=data.get("file"), path=data.get("path")
        )


@dataclass(slots=True)
class Stream(_Model):
    """One audio track or subtitle."""

    index: int = 0
    language: str | None = None
    name: str | None = None
    codec: str | None = None
    channels: int | None = None
    default: bool = False
    forced: bool = False
    impaired: bool = False
    original: bool = False
    external: bool = False


_ART_KEYS = ("poster", "fanart", "thumb", "clearlogo")


def _empty_art() -> dict[str, str | None]:
    return dict.fromkeys(_ART_KEYS)


@dataclass(slots=True)
class MediaItem(_Model):
    """Anything that can be listed, played or browsed."""

    kind: str = "video"
    id: int | None = None
    title: str = ""
    subtitle: str | None = None
    year: int | None = None
    runtime: int | None = None
    rating: float | None = None
    art: dict[str, str | None] = field(default_factory=_empty_art)
    resume: dict[str, float] | None = None
    watched: bool | None = None
    playable: bool = False
    browsable: bool = False
    path: str | None = None
    file: str | None = None
    source: str = "library"
    show: str | None = None
    season: int | None = None
    episode: int | None = None
    artist: str | None = None
    album: str | None = None
    # Detail fields, filled only by `kodi_remote/item`.
    plot: str | None = None
    tagline: str | None = None
    genres: list[str] = field(default_factory=list)
    directors: list[str] = field(default_factory=list)
    studios: list[str] = field(default_factory=list)
    mpaa: str | None = None
    trailer: str | None = None
    date_added: str | None = None
    last_played: str | None = None
    cast: list[dict[str, Any]] = field(default_factory=list)
    streams: dict[str, list[Any]] | None = None
    episodes: int | None = None
    watched_episodes: int | None = None

    def __post_init__(self) -> None:
        """Fill missing picture keys with null."""
        self.art = {**_empty_art(), **(self.art or {})}

    @property
    def ref(self) -> MediaRef | None:
        """The reference that points back at this item."""
        if self.id is not None:
            return MediaRef(kind=self.kind, id=self.id)
        if self.playable and self.file:
            return MediaRef(file=self.file)
        if self.path:
            return MediaRef(path=self.path)
        return None


@dataclass(slots=True)
class PlayerState(_Model):
    """What plays; every field other than ``state`` is empty when it is ``off`` or ``idle``."""

    state: str = "idle"
    player: dict[str, Any] | None = None
    item: MediaItem | None = None
    position: float = 0.0
    duration: float = 0.0
    speed: int = 0
    updated_at: str | None = None
    can_seek: bool = False
    audio_streams: list[Stream] = field(default_factory=list)
    current_audio: int | None = None
    subtitles: list[Stream] = field(default_factory=list)
    current_subtitle: int | None = None
    subtitles_on: bool = False
    audio_delay: float = 0.0
    view_mode: str | None = None
    repeat: str = "off"
    shuffle: bool = False
    queue_position: int | None = None
    queue_length: int = 0
    tech: dict[str, Any] | None = None


@dataclass(slots=True)
class KodiState(_Model):
    """Everything the integration knows about one box right now."""

    available: bool = False
    connection: str = "polling"
    player: PlayerState = field(default_factory=lambda: PlayerState(state="off"))
    window: dict[str, Any] | None = None
    keyboard: dict[str, Any] | None = None
    volume: dict[str, Any] = field(default_factory=lambda: {"level": 0, "muted": False})
    updated_at: str | None = None


@dataclass(slots=True)
class SettingInfo(_Model):
    """One Kodi setting with what a form needs to show it."""

    id: str = ""
    label: str = ""
    help: str | None = None
    section: str = ""
    category: str = ""
    group: int = 0
    type: str = "string"
    value: Any = None
    default: Any = None
    enabled: bool = True
    settable: bool = True
    level: str = "standard"
    parent: str | None = None
    control: dict[str, Any] | None = None
    options: list[dict[str, Any]] | None = None
    minimum: float | None = None
    maximum: float | None = None
    step: float | None = None


@dataclass(slots=True)
class HomeLayout(_Model):
    """The customisable dashboard home."""

    version: int = 1
    rows: list[dict[str, Any]] = field(default_factory=list)
    shortcuts: list[dict[str, Any]] = field(default_factory=list)
    pinned: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def default(cls) -> Self:
        """Return the layout of revision 0."""
        row = lambda i, t, p, s: {"id": i, "title": t, "path": p, "style": s, "limit": 20}  # noqa: E731
        short = lambda i, t, p, ic: {"id": i, "title": t, "path": p, "icon": ic}  # noqa: E731
        return cls(
            rows=[
                row("continue", None, "kodi_remote://continue", "landscape"),
                row("next-episodes", None, "kodi_remote://next-episodes", "landscape"),
                row("recent-movies", None, "kodi_remote://recent-movies", "poster"),
                row("recent-episodes", None, "kodi_remote://recent-episodes", "landscape"),
            ],
            shortcuts=[
                short("movies", "Movies", "videodb://movies/titles/", "mdi:movie"),
                short("tvshows", "TV shows", "videodb://tvshows/titles/", "mdi:television-classic"),
                short("music", "Music", "musicdb://", "mdi:music"),
                short("video-addons", "Video add-ons", "addons://sources/video/", "mdi:puzzle"),
            ],
        )
