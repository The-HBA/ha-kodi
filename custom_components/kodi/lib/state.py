"""Read the whole state of one Kodi box into a `KodiState` (contracts C2); no Home Assistant."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final
from urllib.parse import unquote

from .exceptions import KodiError
from .models import KodiState, MediaItem, PlayerState, Stream

if TYPE_CHECKING:
    from datetime import datetime

    from .client import KodiClient

KEYBOARD_WINDOW: Final = 10103
KEYBOARD_TITLE_LABEL: Final = "Control.GetLabel(311)"

PLAYER_PROPERTIES: Final = [
    "speed",
    "time",
    "totaltime",
    "canseek",
    "audiostreams",
    "currentaudiostream",
    "subtitles",
    "currentsubtitle",
    "subtitleenabled",
    "repeat",
    "shuffled",
    "position",
    "type",
    "playlistid",
]
ITEM_PROPERTIES: Final = [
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
    "year",
    "album",
    "artist",
]
TECH_LABELS: Final = {
    "resolution": "VideoPlayer.VideoResolution",
    "hdr": "VideoPlayer.HdrType",
    "video_codec": "VideoPlayer.VideoCodec",
    "video_decoder": "Player.Process(videodecoder)",
    "fps": "Player.Process(videofps)",
    "audio_codec": "VideoPlayer.AudioCodec",
    "channels": "VideoPlayer.AudioChannels",
    "audio_decoder": "Player.Process(audiodecoder)",
    "screen": "System.ScreenResolution",
}
LIBRARY_KINDS: Final = frozenset({"movie", "episode", "musicvideo", "song"})
PLAYER_TYPES: Final = frozenset({"video", "audio", "picture"})


def offline_state(now: datetime) -> KodiState:
    """Return the state while Kodi cannot be reached."""
    return KodiState(
        available=False,
        connection="offline",
        player=PlayerState(state="off"),
        updated_at=now.isoformat(),
    )


def seconds(value: Any) -> float:
    """Turn Kodi's ``{hours, minutes, seconds, milliseconds}`` into seconds."""
    if not isinstance(value, dict):
        return 0.0
    return (
        value.get("hours", 0) * 3600
        + value.get("minutes", 0) * 60
        + value.get("seconds", 0)
        + value.get("milliseconds", 0) / 1000
    )


def _number(text: Any, kind: type[float | int]) -> Any:
    try:
        return kind(float(text))
    except TypeError, ValueError:
        return None


def _real_picture(url: Any) -> str | None:
    """Keep an ``image://`` URL that points at something (Kodi sends ``image://%20/`` for none)."""
    if not isinstance(url, str) or not url.startswith("image://"):
        return None
    return url if unquote(url[len("image://") :]).strip(" /") else None


def _first_art(art: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        if picture := _real_picture(art.get(key)):
            return picture
    return None


def media_item(raw: dict[str, Any], player_type: str) -> MediaItem:
    """Build the `MediaItem` of ``Player.GetItem``; art stays as Kodi ``image://`` URLs."""
    kind = raw.get("type") if raw.get("type") in LIBRARY_KINDS else None
    kind = kind or ("audio" if player_type == "audio" else "video")
    item_id = raw.get("id") if isinstance(raw.get("id"), int) and raw["id"] >= 0 else None
    title = (raw.get("title") or raw.get("label") or "").strip()
    file = raw.get("file") or None
    if isinstance(file, str) and file.startswith(("http://", "https://")) and item_id is not None:
        file = None
    art = raw.get("art") if isinstance(raw.get("art"), dict) else {}
    season = raw.get("season") if raw.get("season", -1) >= 0 else None
    episode = raw.get("episode") if raw.get("episode", -1) >= 0 else None
    show = raw.get("showtitle") or None
    artists = raw.get("artist") or []
    artist = ", ".join(artists) if isinstance(artists, list) else (artists or None)
    album = raw.get("album") or None
    year = raw.get("year") or None
    subtitle: str | None = None
    if kind == "episode" and season is not None and episode is not None:
        subtitle = f"S{season:02d}E{episode:02d}" + (f" · {show}" if show else "")
    elif kind == "movie" and year:
        subtitle = str(year)
    elif kind == "song" and (artist or album):
        subtitle = " · ".join(x for x in (artist, album) if x)
    resume = raw.get("resume") or {}
    return MediaItem(
        kind=kind,
        id=item_id,
        title=title,
        subtitle=subtitle,
        year=year,
        runtime=raw.get("runtime") or None,
        rating=raw.get("rating") or None,
        art={
            "poster": _first_art(art, "poster", "tvshow.poster", "album.thumb", "thumb"),
            "fanart": _first_art(art, "fanart", "tvshow.fanart"),
            "thumb": _first_art(art, "thumb", "poster"),
            "clearlogo": _first_art(art, "clearlogo", "tvshow.clearlogo"),
        },
        resume=(
            {"position": float(resume["position"]), "total": float(resume.get("total", 0))}
            if resume.get("position")
            else None
        ),
        watched=raw["playcount"] > 0 if isinstance(raw.get("playcount"), int) else None,
        playable=True,
        file=file,
        source=(
            "library"
            if item_id is not None
            else (
                file.split("/")[2]
                if isinstance(file, str) and file.startswith("plugin://")
                else "files"
            )
        ),
        show=show,
        season=season,
        episode=episode,
        artist=artist or None,
        album=album,
    )


def _stream(raw: dict[str, Any], *, audio: bool) -> Stream:
    name = raw.get("name") or None
    return Stream(
        index=raw.get("index", 0),
        language=raw.get("language") or None,
        name=name,
        codec=(raw.get("codec") or None) if audio else None,
        channels=(raw.get("channels") or None) if audio else None,
        default=bool(raw.get("isdefault", False)),
        forced=bool(raw.get("isforced", False)),
        impaired=bool(raw.get("isimpaired", False)),
        original=bool(raw.get("isoriginal", False)),
        # Kodi gives no flag; a subtitle loaded by `Player.AddSubtitle` carries "(External)".
        external=(not audio) and "(external)" in (name or "").lower(),
    )


def tech_info(labels: dict[str, Any]) -> dict[str, Any]:
    """Turn the info labels into the `tech` object."""

    def text(key: str) -> str:
        return str(labels.get(TECH_LABELS[key]) or "").strip()

    hdr = text("hdr").lower()
    screen = text("screen").split(" - ")[0] or None
    return {
        "resolution": text("resolution") or None,
        "hdr": None if hdr in ("", "sdr") else hdr,
        "video_codec": text("video_codec") or None,
        "video_decoder": text("video_decoder") or None,
        "fps": _number(text("fps"), float),
        "audio_codec": text("audio_codec") or None,
        "channels": _number(text("channels"), int),
        "passthrough": text("audio_decoder").startswith("pt-"),
        "screen": screen,
    }


def _ok(value: Any) -> Any:
    return None if isinstance(value, KodiError) else value


async def _player_state(
    client: KodiClient, active: dict[str, Any], *, caching: bool, now: datetime
) -> PlayerState:
    player_id = active.get("playerid", 1)
    player_type = active.get("type") if active.get("type") in PLAYER_TYPES else "video"
    calls: list[tuple[str, dict[str, Any] | None]] = [
        ("Player.GetProperties", {"playerid": player_id, "properties": PLAYER_PROPERTIES}),
        ("Player.GetItem", {"playerid": player_id, "properties": ITEM_PROPERTIES}),
        (
            "Playlist.GetItems",
            {"playlistid": player_id, "properties": ["title"], "limits": {"start": 0, "end": 1}},
        ),
    ]
    if player_type == "video":
        calls += [
            ("XBMC.GetInfoLabels", {"labels": list(TECH_LABELS.values())}),
            ("Player.GetAudioDelay", None),
            ("Player.GetViewMode", None),
        ]
    results = [_ok(r) for r in await client.batch(calls, return_exceptions=True)]
    results += [None] * (6 - len(results))
    props, item, queue, labels, delay, view = results
    props = props or {}
    item_raw = (item or {}).get("item") or {}
    current_audio = (props.get("currentaudiostream") or {}).get("index")
    current_sub = (props.get("currentsubtitle") or {}).get("index")
    speed = props.get("speed", 1)
    queue_position = props.get("position")
    return PlayerState(
        state="paused" if speed == 0 else ("buffering" if caching else "playing"),
        player={"id": player_id, "type": player_type},
        item=media_item(item_raw, player_type),
        position=seconds(props.get("time")),
        duration=seconds(props.get("totaltime")),
        speed=speed,
        updated_at=now.isoformat(),
        can_seek=bool(props.get("canseek", False)),
        audio_streams=[_stream(s, audio=True) for s in props.get("audiostreams") or []],
        current_audio=current_audio,
        subtitles=[_stream(s, audio=False) for s in props.get("subtitles") or []],
        current_subtitle=current_sub if props.get("subtitleenabled") or current_sub else None,
        subtitles_on=bool(props.get("subtitleenabled", False)),
        audio_delay=float((delay or {}).get("offset", 0.0)),
        view_mode=(view or {}).get("viewmode"),
        repeat=props.get("repeat", "off"),
        shuffle=bool(props.get("shuffled", False)),
        queue_position=queue_position
        if isinstance(queue_position, int) and queue_position >= 0
        else None,
        queue_length=((queue or {}).get("limits") or {}).get("total", 0),
        tech=tech_info(labels) if labels is not None else None,
    )


async def fetch_state(client: KodiClient, now: datetime) -> KodiState:
    """Ask Kodi for everything the cards show. Connection errors are raised.

    ``connection`` is left at ``polling``; the coordinator sets it.
    """
    active, application, gui, booleans = await client.batch(
        [
            ("Player.GetActivePlayers", None),
            ("Application.GetProperties", {"properties": ["volume", "muted"]}),
            ("GUI.GetProperties", {"properties": ["currentwindow"]}),
            (
                "XBMC.GetInfoBooleans",
                {"booleans": ["Player.Caching", f"Window.IsVisible({KEYBOARD_WINDOW})"]},
            ),
        ],
        return_exceptions=True,
    )
    active, application, gui, booleans = (_ok(x) for x in (active, application, gui, booleans))
    booleans = booleans or {}
    players = [p for p in active or [] if p.get("type") in PLAYER_TYPES]
    player = (
        await _player_state(
            client, players[0], caching=bool(booleans.get("Player.Caching")), now=now
        )
        if players
        else PlayerState(state="idle")
    )
    window = (gui or {}).get("currentwindow") or {}
    keyboard = None
    if booleans.get(f"Window.IsVisible({KEYBOARD_WINDOW})"):
        try:
            title = (await client.call("XBMC.GetInfoLabels", {"labels": [KEYBOARD_TITLE_LABEL]}))[
                KEYBOARD_TITLE_LABEL
            ]
        except KodiError, KeyError, TypeError:
            title = ""
        keyboard = {"title": title or "", "type": "keyboard", "value": ""}
    return KodiState(
        available=True,
        connection="polling",
        player=player,
        window=(
            {"id": window.get("id"), "name": str(window.get("label", "")).lower().replace(" ", "")}
            if window
            else None
        ),
        keyboard=keyboard,
        volume={
            "level": (application or {}).get("volume", 0),
            "muted": bool((application or {}).get("muted", False)),
        },
        updated_at=now.isoformat(),
    )
