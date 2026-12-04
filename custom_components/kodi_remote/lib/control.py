"""The fixed list of `control` actions (contracts C1) as Kodi calls; no Home Assistant."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final

from .exceptions import KodiError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from .client import KodiClient

NAVIGATION: Final = {
    "up": "Input.Up",
    "down": "Input.Down",
    "left": "Input.Left",
    "right": "Input.Right",
    "select": "Input.Select",
    "back": "Input.Back",
    "home": "Input.Home",
    "info": "Input.Info",
    "context_menu": "Input.ContextMenu",
    "osd": "Input.ShowOSD",
}
SEEK_STEPS: Final = {
    "small_forward": "smallforward",
    "small_backward": "smallbackward",
    "big_forward": "bigforward",
    "big_backward": "bigbackward",
}
SPEEDS: Final = (-32, -16, -8, -4, -2, -1, 0, 1, 2, 4, 8, 16, 32)
VIEW_MODES: Final = (
    "normal",
    "zoom",
    "stretch4x3",
    "widezoom",
    "stretch16x9",
    "original",
    "stretch16x9nonlin",
    "zoom120width",
    "zoom110width",
)
REPEAT_MODES: Final = ("off", "one", "all", "cycle")
MAX_VOLUME: Final = 100
MAX_AUDIO_DELAY: Final = 10
MAX_TEXT: Final = 4096


class ControlError(KodiError):
    """A refused action; ``code`` is `invalid_format`, `no_player` or `not_supported`."""

    def __init__(self, code: str, message: str = "") -> None:
        """Keep the shared error code next to the message."""
        super().__init__(message or code)
        self.code = code


def bad(message: str) -> ControlError:
    """Return the error for a wrong or missing ``value``."""
    return ControlError("invalid_format", message)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _int(value: Any, name: str, low: int = 0, high: int | None = None) -> int:
    if not _is_int(value) or value < low or (high is not None and value > high):
        raise bad(f"value must be an integer {low}..{high if high is not None else ''}: {name}")
    return value


def _none(value: Any, action: str) -> None:
    if value is not None:
        raise bad(f"{action} takes no value")


def _prev_next(value: Any, action: str) -> int | str:
    if value in ("next", "previous"):
        return value
    if _is_int(value) and value >= 0:
        return value
    raise bad(f"{action} needs an index or next or previous")


type Runner = Callable[[KodiClient, Any, "Target"], Awaitable[None]]


class Target:
    """The active player and the queue that queue actions work on (found only when needed)."""

    def __init__(self, player_id: int | None, playlist_id: int) -> None:
        """Hold the ids; ``player_id`` is None when nothing plays."""
        self._player_id = player_id
        self.playlist_id = playlist_id

    @property
    def player_id(self) -> int:
        """The active player; raises `no_player` when nothing plays."""
        if self._player_id is None:
            raise ControlError("no_player", "nothing is playing")
        return self._player_id


class Action:
    """One entry of the list: whether it needs a player, and what it does."""

    def __init__(self, run: Runner, *, needs_player: bool = False) -> None:
        """Keep the runner."""
        self.run = run
        self.needs_player = needs_player


ACTIONS: dict[str, Action] = {}


def action(*names: str, needs_player: bool = False) -> Callable[[Runner], Runner]:
    """Register a runner under one or more action names."""

    def register(run: Runner) -> Runner:
        for name in names:
            ACTIONS[name] = Action(
                lambda client, value, target, _n=name, _r=run: _r(client, (_n, value), target),
                needs_player=needs_player,
            )
        return run

    return register


# Runners get ``(action_name, value)`` as their value argument.


@action(*NAVIGATION)
async def _navigate(client: KodiClient, av: Any, target: Target) -> None:
    name, value = av
    _none(value, name)
    await client.call(NAVIGATION[name])


@action("fullscreen")
async def _fullscreen(client: KodiClient, av: Any, target: Target) -> None:
    _none(av[1], "fullscreen")
    await client.call("GUI.SetFullscreen", {"fullscreen": "toggle"})


@action("send_text")
async def _send_text(client: KodiClient, av: Any, target: Target) -> None:
    value = av[1]
    if not isinstance(value, dict) or not isinstance(value.get("text"), str):
        raise bad("send_text needs {text: string, done: bool}")
    done = value.get("done", True)
    if not isinstance(done, bool) or len(value["text"]) > MAX_TEXT:
        raise bad("send_text needs {text: string, done: bool}")
    await client.call("Input.SendText", {"text": value["text"], "done": done})


@action("activate_window")
async def _activate_window(client: KodiClient, av: Any, target: Target) -> None:
    value = av[1]
    if not isinstance(value, dict) or not isinstance(value.get("window"), str | int):
        raise bad("activate_window needs {window: string, parameters: [string]}")
    parameters = value.get("parameters")
    if parameters is not None and not (
        isinstance(parameters, list) and all(isinstance(p, str) for p in parameters)
    ):
        raise bad("parameters must be a list of strings")
    params: dict[str, Any] = {"window": value["window"]}
    if parameters:
        params["parameters"] = parameters
    await client.call("GUI.ActivateWindow", params)


@action("play_pause", needs_player=True)
async def _play_pause(client: KodiClient, av: Any, target: Target) -> None:
    _none(av[1], "play_pause")
    await client.call("Player.PlayPause", {"playerid": target.player_id})


@action("stop", needs_player=True)
async def _stop(client: KodiClient, av: Any, target: Target) -> None:
    _none(av[1], "stop")
    await client.call("Player.Stop", {"playerid": target.player_id})


@action("next", "previous", needs_player=True)
async def _go(client: KodiClient, av: Any, target: Target) -> None:
    name, value = av
    _none(value, name)
    await client.call("Player.GoTo", {"playerid": target.player_id, "to": name})


@action("seek", needs_player=True)
async def _seek(client: KodiClient, av: Any, target: Target) -> None:
    value = av[1]
    if not isinstance(value, dict) or len(value) != 1:
        raise bad("seek needs exactly one of position, percentage, step, seconds")
    (key, given), *_ = value.items()
    if key == "position" and _is_number(given) and given >= 0:
        millis = round(given * 1000)
        hours, rest = divmod(millis, 3_600_000)
        minutes, rest = divmod(rest, 60_000)
        secs, millis = divmod(rest, 1000)
        seek: dict[str, Any] = {
            "time": {"hours": hours, "minutes": minutes, "seconds": secs, "milliseconds": millis}
        }
    elif key == "percentage" and _is_number(given) and 0 <= given <= MAX_VOLUME:
        seek = {"percentage": float(given)}
    elif key == "step" and given in SEEK_STEPS:
        seek = {"step": SEEK_STEPS[given]}
    elif key == "seconds" and _is_int(given):
        seek = {"seconds": given}
    else:
        raise bad("seek needs exactly one of position, percentage, step, seconds")
    await client.call("Player.Seek", {"playerid": target.player_id, "value": seek})


@action("speed", needs_player=True)
async def _speed(client: KodiClient, av: Any, target: Target) -> None:
    value = av[1]
    if not _is_int(value) or value not in SPEEDS:
        raise bad(f"speed must be one of {SPEEDS}")
    await client.call("Player.SetSpeed", {"playerid": target.player_id, "speed": value})


@action("volume_set")
async def _volume_set(client: KodiClient, av: Any, target: Target) -> None:
    await client.call("Application.SetVolume", {"volume": _int(av[1], "volume_set", 0, MAX_VOLUME)})


@action("volume_up", "volume_down")
async def _volume_step(client: KodiClient, av: Any, target: Target) -> None:
    name, value = av
    _none(value, name)
    await client.call(
        "Application.SetVolume", {"volume": "increment" if name == "volume_up" else "decrement"}
    )


@action("mute")
async def _mute(client: KodiClient, av: Any, target: Target) -> None:
    value = av[1]
    if value is not None and not isinstance(value, bool):
        raise bad("mute needs a boolean or no value")
    await client.call("Application.SetMute", {"mute": "toggle" if value is None else value})


@action("audio_stream", needs_player=True)
async def _audio_stream(client: KodiClient, av: Any, target: Target) -> None:
    stream = _prev_next(av[1], "audio_stream")
    await client.call("Player.SetAudioStream", {"playerid": target.player_id, "stream": stream})


@action("subtitle", needs_player=True)
async def _subtitle(client: KodiClient, av: Any, target: Target) -> None:
    subtitle = _prev_next(av[1], "subtitle")
    await client.call(
        "Player.SetSubtitle",
        {"playerid": target.player_id, "subtitle": subtitle, "enable": True},
    )


@action("subtitles_on", needs_player=True)
async def _subtitles_on(client: KodiClient, av: Any, target: Target) -> None:
    if not isinstance(av[1], bool):
        raise bad("subtitles_on needs a boolean")
    await client.call(
        "Player.SetSubtitle",
        {"playerid": target.player_id, "subtitle": "on" if av[1] else "off"},
    )


@action("audio_delay", needs_player=True)
async def _audio_delay(client: KodiClient, av: Any, target: Target) -> None:
    value = av[1]
    if not _is_number(value) or abs(value) > MAX_AUDIO_DELAY:
        raise bad("audio_delay needs a number from -10 to 10")
    await client.call(
        "Player.SetAudioDelay",
        {"playerid": target.player_id, "offset": round(round(value / 0.025) * 0.025, 3)},
    )


@action("view_mode", needs_player=True)
async def _view_mode(client: KodiClient, av: Any, target: Target) -> None:
    if av[1] not in VIEW_MODES:
        raise bad(f"view_mode must be one of {VIEW_MODES}")
    await client.call("Player.SetViewMode", {"viewmode": av[1]})


@action("repeat", needs_player=True)
async def _repeat(client: KodiClient, av: Any, target: Target) -> None:
    if av[1] not in REPEAT_MODES:
        raise bad(f"repeat must be one of {REPEAT_MODES}")
    await client.call("Player.SetRepeat", {"playerid": target.player_id, "repeat": av[1]})


@action("shuffle", needs_player=True)
async def _shuffle(client: KodiClient, av: Any, target: Target) -> None:
    if not isinstance(av[1], bool):
        raise bad("shuffle needs a boolean")
    await client.call("Player.SetShuffle", {"playerid": target.player_id, "shuffle": av[1]})


@action("queue_play", needs_player=True)
async def _queue_play(client: KodiClient, av: Any, target: Target) -> None:
    await client.call(
        "Player.GoTo", {"playerid": target.player_id, "to": _int(av[1], "queue_play")}
    )


@action("queue_remove")
async def _queue_remove(client: KodiClient, av: Any, target: Target) -> None:
    await client.call(
        "Playlist.Remove",
        {"playlistid": target.playlist_id, "position": _int(av[1], "queue_remove")},
    )


@action("queue_move")
async def _queue_move(client: KodiClient, av: Any, target: Target) -> None:
    value = av[1]
    if not isinstance(value, dict) or set(value) != {"from", "to"}:
        raise bad("queue_move needs {from: int, to: int}")
    start, end = _int(value["from"], "from"), _int(value["to"], "to")
    step = 1 if end > start else -1
    for position in range(start, end, step):  # Kodi only swaps, so move one place at a time
        await client.call(
            "Playlist.Swap",
            {
                "playlistid": target.playlist_id,
                "position1": position,
                "position2": position + step,
            },
        )


@action("queue_clear")
async def _queue_clear(client: KodiClient, av: Any, target: Target) -> None:
    _none(av[1], "queue_clear")
    await client.call("Playlist.Clear", {"playlistid": target.playlist_id})


async def find_target(client: KodiClient) -> Target:
    """Look up the active player; queue actions use its queue, else the video queue (1)."""
    players = await client.call("Player.GetActivePlayers") or []
    active = next((p for p in players if p.get("type") in ("video", "audio")), None)
    if active is None:
        return Target(None, 1)
    return Target(active["playerid"], active["playerid"])


async def perform(client: KodiClient, name: str, value: Any = None) -> None:
    """Run one action; raises `ControlError` for a wrong name, value or missing player."""
    spec = ACTIONS.get(name)
    if spec is None:
        raise bad(f"unknown action {name}")
    target = (
        await find_target(client)
        if spec.needs_player or name.startswith("queue_")
        else Target(None, 1)
    )
    if spec.needs_player:
        _ = target.player_id  # raises no_player
    await spec.run(client, value, target)
