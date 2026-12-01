"""What every part of the simulator shares: errors, the box's state and its clock."""

from __future__ import annotations

from dataclasses import dataclass, field
import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

    from .store import FixtureStore

READ_ONLY = {"Ping", "Version", "Permission", "Introspect", "PrepareDownload"}
WINDOWS = {
    "home": (10000, "Home"),
    "videos": (10025, "Videos"),
    "video": (10025, "Videos"),
    "music": (10502, "Music"),
    "musiclibrary": (10502, "Music"),
    "settings": (10004, "Settings"),
    "fullscreenvideo": (12005, "Fullscreen video"),
    "virtualkeyboard": (10103, "Virtual keyboard"),
}
HOME = WINDOWS["home"]
KEYBOARD_WINDOW = WINDOWS["virtualkeyboard"]
FULLSCREEN_VIDEO = WINDOWS["fullscreenvideo"]


def rpc(*names: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Mark a method as the answer to these JSON-RPC methods."""

    def mark(function: Callable[..., Any]) -> Callable[..., Any]:
        function.rpc_names = names  # type: ignore[attr-defined]
        return function

    return mark


class RpcError(Exception):
    """A JSON-RPC error answer."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code, self.message, self.data = code, message, data

    @property
    def body(self) -> dict[str, Any]:
        body: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.data is not None:
            body["data"] = self.data
        return body


def invalid_params(method: str | None = None, message: str = "", name: str = "") -> RpcError:
    data = None
    if method:
        stack = {"message": message, **({"name": name} if name else {})}
        data = {"method": method, "stack": stack}
    return RpcError(-32602, "Invalid params.", data)


def failed() -> RpcError:
    return RpcError(-32100, "Failed to execute method.")


def is_write(method: str) -> bool:
    """Whether a call changes something on the box (everything but the Get... calls)."""
    name = method.partition(".")[2]
    return not (name.startswith("Get") or name in READ_ONLY)


def time_dict(seconds: float) -> dict[str, int]:
    millis = round(max(seconds, 0) * 1000)
    hours, rest = divmod(millis, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, millis = divmod(rest, 1000)
    return {"hours": hours, "milliseconds": millis, "minutes": minutes, "seconds": secs}


def seconds_of(value: dict[str, int]) -> float:
    return (
        value.get("hours", 0) * 3600
        + value.get("minutes", 0) * 60
        + value.get("seconds", 0)
        + value.get("milliseconds", 0) / 1000
    )


@dataclass
class Call:
    """One call the simulator answered."""

    method: str
    params: dict[str, Any]


@dataclass
class Playing:
    """What the player is doing."""

    id: int
    type: str
    item: dict[str, Any]
    flavour: str
    duration: float
    position: float
    since: float
    speed: int = 1
    audiostreams: list[dict[str, Any]] = field(default_factory=list)
    subtitles: list[dict[str, Any]] = field(default_factory=list)
    videostreams: list[dict[str, Any]] = field(default_factory=list)
    audio: int = 0
    subtitle: int | None = None
    subtitle_on: bool = False
    queue_position: int = 0
    repeat: str = "off"
    shuffled: bool = False
    audio_delay: float = 0.0
    view_mode: dict[str, Any] = field(
        default_factory=lambda: {
            "nonlinearstretch": False,
            "pixelratio": 1.0,
            "verticalshift": 0.0,
            "viewmode": "normal",
            "zoom": 1.0,
        }
    )

    @property
    def status(self) -> str:
        return "paused" if self.speed == 0 else "playing"


@dataclass
class StartSequence:
    """How long a start takes on the simulator's clock (seconds)."""

    media_delay: float = 1.0  # `Player.HasMedia` is true, no player yet
    buffer_delay: float = 0.5  # the player is there and `Player.Caching` is true


@dataclass
class Starting:
    """An item that was opened and has not started yet."""

    queue: int
    position: int
    resume: bool | None
    started: float


@dataclass
class Keyboard:
    """An on-screen keyboard that Kodi is showing."""

    title: str
    type: str = "keyboard"
    value: str = ""


class Core:
    """The state of the simulated box, with the clock and the notification queue."""

    store: FixtureStore

    def __init__(self) -> None:
        self.player: Playing | None = None
        self.last_player: Playing | None = None  # what played last, for the info labels
        self.start_sequence: StartSequence | None = None
        self.starting: Starting | None = None
        self.buffering_until: float | None = None
        self.playlists: dict[int, list[dict[str, Any]]] = {0: [], 1: []}
        self.volume = 100
        self.muted = False
        self.window = HOME
        self.keyboard: Keyboard | None = None
        self.typed: list[str] = []
        self.caching = False
        self.settings: dict[str, Any] = {}
        #: Add-ons a test installs (Addons.GetAddons shape) and enabled flags that were changed.
        self.extra_addons: list[dict[str, Any]] = []
        self.addon_enabled: dict[str, bool] = {}
        #: Changes made through VideoLibrary.Set*Details: (kind, id) -> properties.
        self.edits: dict[tuple[str, int], dict[str, Any]] = {}
        #: How long a recorded call that timed out on the box hangs here, in seconds.
        self.hang_seconds = 1.0
        self.calls: list[Call] = []
        self.writes: list[Call] = []
        self.notifications: list[dict[str, Any]] = []
        self.pending: list[dict[str, Any]] = []
        self.skew = 0.0
        self.handlers: dict[str, Callable[[dict[str, Any]], Any]] = {}

    # --- clock -------------------------------------------------------------------------

    def now(self) -> float:
        return time.monotonic() + self.skew

    def advance(self, seconds: float) -> None:
        """Let time pass: a playing item moves on by `seconds` times its speed."""
        self.skew += seconds

    def position(self, player: Playing) -> float:
        moved = (self.now() - player.since) * player.speed
        return min(max(player.position + moved, 0.0), player.duration)

    def set_position(self, player: Playing, seconds: float) -> None:
        player.position = min(max(seconds, 0.0), player.duration)
        player.since = self.now()

    def set_speed(self, player: Playing, speed: int) -> None:
        self.set_position(player, self.position(player))
        player.speed = speed

    # --- notifications -----------------------------------------------------------------

    def notify(self, method: str, data: Any) -> None:
        message = {"jsonrpc": "2.0", "method": method, "params": {"data": data, "sender": "xbmc"}}
        self.notifications.append(message)
        self.pending.append(message)

    def player_data(self, player: Playing) -> dict[str, Any]:
        item = player.item
        ref = (
            {"type": item["type"], "id": item["id"]}
            if item.get("id") is not None
            else {"type": "unknown", "title": item.get("label", "")}
        )
        return {"item": ref, "player": {"playerid": player.id, "speed": player.speed}}

    # --- keyboard ----------------------------------------------------------------------

    def show_keyboard(self, title: str, kind: str, value: str) -> None:
        self.keyboard = Keyboard(title, kind, value)
        self.window = KEYBOARD_WINDOW
        self.notify("Input.OnInputRequested", {"title": title, "type": kind, "value": value})

    def close_keyboard(self, text: str | None = None) -> None:
        if not self.keyboard:
            return
        if text is not None:
            self.typed.append(text)
        self.keyboard = None
        self.window = FULLSCREEN_VIDEO if self.player else HOME
        self.notify("Input.OnInputFinished", None)
