"""One coordinator per Kodi box: the live `KodiState`, by websocket push or by polling."""

from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timedelta
import logging
import time
from typing import TYPE_CHECKING, Any, Final

from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CONF_SCAN_INTERVAL_ACTIVE,
    CONF_SCAN_INTERVAL_IDLE,
    CONF_USE_WEBSOCKET,
    CONF_WS_PORT,
    DEFAULT_SCAN_INTERVAL_ACTIVE,
    DEFAULT_SCAN_INTERVAL_IDLE,
    DEFAULT_WS_PORT,
    DOMAIN,
)
from .lib.exceptions import KodiAuthError, KodiError
from .lib.pictures import PictureCache
from .lib.push import KodiPush
from .lib.state import fetch_state, offline_state

if TYPE_CHECKING:
    import asyncio
    from collections.abc import Callable

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from .lib.client import KodiClient
    from .lib.models import KodiState

_LOGGER = logging.getLogger(__name__)

#: A position this far from where the client expects it counts as a change (contracts, C1).
POSITION_TOLERANCE: Final = 2.0
#: Notifications after which the position must be sent again.
FORCE_METHODS: Final = frozenset({"Player.OnSeek", "Player.OnPlay", "Player.OnStop"})
KEEP_ALIVE: Final = "keep-alive"
#: Picture URLs remembered per box, and how long a signed path is reused (signed for 24 h).
MAX_ISSUED: Final = 4096
SIGN_REUSE: Final = 23 * 3600


def _without_clock(state: KodiState) -> dict[str, Any]:
    data = state.to_dict()
    data["updated_at"] = None
    if data["player"]:
        data["player"]["updated_at"] = None
        data["player"]["position"] = None
    return data


def _expected_position(state: KodiState, at: datetime) -> float:
    """Where the client thinks the position is at ``at``."""
    player = state.player
    if not player.updated_at or player.state != "playing":
        return player.position
    moved = (at - datetime.fromisoformat(player.updated_at)).total_seconds() * player.speed
    return min(max(player.position + moved, 0.0), player.duration or float("inf"))


def state_changed(old: KodiState, new: KodiState) -> bool:
    """Whether ``new`` differs from ``old`` in a way a client cannot work out itself."""
    if _without_clock(old) != _without_clock(new):
        return True
    if new.player.updated_at is None:
        return False
    at = datetime.fromisoformat(new.player.updated_at)
    return abs(_expected_position(old, at) - new.player.position) > POSITION_TOLERANCE


class KodiCoordinator(DataUpdateCoordinator["KodiState"]):
    """Keeps the state of one box; pushes it to listeners when something changes."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: KodiClient) -> None:
        """Create the coordinator; `async_start` makes it run."""
        self.client = client
        self.pictures = PictureCache()
        #: Kodi picture URLs this integration handed out -> (sign time, signed path); only
        #: these are served by the picture proxy. Least recently used go first.
        self._issued: OrderedDict[str, tuple[float, str]] = OrderedDict()
        options = entry.options
        self._active = float(options.get(CONF_SCAN_INTERVAL_ACTIVE, DEFAULT_SCAN_INTERVAL_ACTIVE))
        self._idle = float(options.get(CONF_SCAN_INTERVAL_IDLE, DEFAULT_SCAN_INTERVAL_IDLE))
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=timedelta(seconds=self._idle),
            always_update=False,
        )
        self.auth_failed = False
        #: Device model and Kodi version, read once at setup (`entity.fetch_details`).
        self.details: dict[str, str | None] = {}
        self._subscribers = 0
        self._push: KodiPush | None = None
        self._push_up = False
        self._push_keyboard: dict[str, Any] | None = None
        self._kick_task: asyncio.Task[None] | None = None
        self._dirty = False
        self._force = False
        self._keep_alive: Callable[[], None] | None = None

    # --- pictures the proxy may serve --------------------------------------------------

    def register_picture(self, kodi_url: str) -> None:
        """Remember a Kodi picture URL that was handed to a client (browse and search call this)."""
        if kodi_url in self._issued:
            self._issued.move_to_end(kodi_url)
            return
        self._issued[kodi_url] = (0.0, "")
        while len(self._issued) > MAX_ISSUED:
            self._issued.popitem(last=False)

    def is_issued(self, kodi_url: str) -> bool:
        """Whether this integration handed out the URL."""
        if kodi_url in self._issued:
            self._issued.move_to_end(kodi_url)
            return True
        return False

    def signed_picture(self, kodi_url: str, sign: Callable[[], str]) -> str:
        """Return the signed path of an issued URL, signing again only near its expiry."""
        self.register_picture(kodi_url)
        signed_at, signed = self._issued[kodi_url]
        if signed and time.monotonic() - signed_at < SIGN_REUSE:
            return signed
        signed = sign()
        self._issued[kodi_url] = (time.monotonic(), signed)
        return signed

    # --- life cycle --------------------------------------------------------------------

    async def async_start(self) -> None:
        """Read the state once, then keep it fresh (and open the websocket when wanted)."""
        await self.async_config_entry_first_refresh()
        # Polling runs only while something listens; this listener keeps it running.
        self._keep_alive = self.async_add_listener(lambda: None)
        entry = self.config_entry
        # An entry of the built-in integration stores `ws_port: None` for "no websocket".
        ws_port = entry.data.get(CONF_WS_PORT, DEFAULT_WS_PORT)
        if ws_port and entry.options.get(CONF_USE_WEBSOCKET, True):
            self._push = KodiPush(
                async_get_clientsession(self.hass),
                self.client.host,
                int(ws_port),
                on_message=self._on_push_message,
                on_connection=self._on_push_connection,
            )
            self._push.start()

    async def async_stop(self) -> None:
        """Stop the websocket, the timer and any refresh in flight."""
        if self._push is not None:
            await self._push.stop()
            self._push = None
        if self._keep_alive is not None:
            self._keep_alive()
            self._keep_alive = None
        if self._kick_task is not None:
            self._kick_task.cancel()
            self._kick_task = None
        await self.async_shutdown()

    # --- connection and rate -----------------------------------------------------------

    @property
    def push_connected(self) -> bool:
        """Whether Kodi's websocket is open."""
        return self._push_up

    @property
    def subscribers(self) -> int:
        """How many cards or dashboards are subscribed."""
        return self._subscribers

    def async_subscribe(self) -> Callable[[], None]:
        """Count one subscriber (polling goes fast); call the result when it leaves."""
        self._subscribers += 1
        self._reschedule()
        released = False

        def release() -> None:
            nonlocal released
            if released:
                return
            released = True
            self._subscribers -= 1
            self._reschedule()

        return release

    def _interval(self, state: KodiState | None = None) -> float:
        state = state or self.data
        if self._push_up:
            return self._idle  # the websocket reports changes; this only checks now and then
        playing = state is not None and state.player.state not in ("off", "idle")
        return self._active if self._subscribers or playing else self._idle

    def _reschedule(self) -> None:
        interval = timedelta(seconds=self._interval())
        if interval != self.update_interval:
            self.update_interval = interval
            self._schedule_refresh()

    # --- push --------------------------------------------------------------------------

    def _on_push_connection(self, up: bool) -> None:
        self._push_up = up
        self._push_keyboard = None  # a keyboard seen on an earlier socket may be gone
        self._force = True
        self._kick()

    def _on_push_message(self, method: str, data: Any) -> None:
        if method == "Input.OnInputRequested" and isinstance(data, dict):
            self._push_keyboard = {
                "title": str(data.get("title", "")),
                "type": str(data.get("type", "keyboard")),
                "value": str(data.get("value", "")),
            }
        elif method == "Input.OnInputFinished":
            self._push_keyboard = None
        if method in FORCE_METHODS or method.startswith("Input."):
            self._force = True
        self._kick()

    def _kick(self) -> None:
        """Refresh soon; changes that arrive meanwhile share one more refresh."""
        if self._kick_task is not None and not self._kick_task.done():
            self._dirty = True
            return
        self._kick_task = self.config_entry.async_create_background_task(
            self.hass, self._kick_loop(), f"{DOMAIN} refresh"
        )

    async def _kick_loop(self) -> None:
        while True:
            self._dirty = False
            await self.async_refresh()
            if not self._dirty:
                return

    def async_kick(self) -> None:
        """Ask for a refresh now (after a command) without waiting for it."""
        self._force = True
        self._kick()

    # --- reading -----------------------------------------------------------------------

    async def _async_update_data(self) -> KodiState:
        now = dt_util.now()
        try:
            fresh = await fetch_state(self.client, now)
        except KodiAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except KodiError as err:
            _LOGGER.debug("Kodi does not answer: %s", err)
            fresh = offline_state(now)
        if fresh.available:
            fresh.connection = "websocket" if self._push_up else "polling"
            if self._push_up and self._push_keyboard is not None:
                fresh.keyboard = self._push_keyboard
        force, self._force = self._force, False
        old = self.data
        new = fresh if old is None or force or state_changed(old, fresh) else old
        # The refresh that is running schedules the next one with this interval.
        self.update_interval = timedelta(seconds=self._interval(new))
        return new
