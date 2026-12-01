"""Websocket commands of docs/contracts.md (C1): one handler per command, in one registry.

To add a command: write ``async def handler(hass, connection, msg, entry)`` and put
``@command("kodi_remote/<name>", {<fields>}, access="user" | "admin" | "always_admin")`` above
it. The wrapper finds the box (``entry_id`` or ``device_id``), checks access, and turns Kodi
errors into the shared error codes; handlers just do the work and call ``connection.send_result``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import device_registry as dr
import voluptuous as vol

from .const import CONF_OPEN_ADMIN, DOMAIN
from .image_view import sign_state_art
from .lib.control import ACTIONS, perform
from .lib.exceptions import KodiAuthError, KodiError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from .coordinator import KodiCoordinator

type Handler = Callable[
    [HomeAssistant, websocket_api.ActiveConnection, dict[str, Any], ConfigEntry], Awaitable[None]
]

USER: Final = "user"
ADMIN: Final = "admin"
ALWAYS_ADMIN: Final = "always_admin"
REGISTERED: Final = f"{DOMAIN}_websocket_registered"

TARGET: Final = {vol.Optional("entry_id"): str, vol.Optional("device_id"): str}


@dataclass(frozen=True, slots=True)
class Command:
    """One registered command."""

    type: str
    schema: dict[Any, Any]
    handler: Handler
    access: str = USER


COMMANDS: dict[str, Command] = {}


def command(
    type_: str, schema: dict[Any, Any] | None = None, *, access: str = USER
) -> Callable[[Handler], Handler]:
    """Register a handler under a command type."""

    def register(handler: Handler) -> Handler:
        COMMANDS[type_] = Command(type_, schema or {}, handler, access)
        return handler

    return register


# --- shared helpers --------------------------------------------------------------------


def coordinator_of(hass: HomeAssistant, entry: ConfigEntry) -> KodiCoordinator:
    """Return the coordinator of a loaded entry."""
    return hass.data[DOMAIN][entry.entry_id]


def find_entry(hass: HomeAssistant, msg: dict[str, Any]) -> ConfigEntry | None:
    """Return the loaded Kodi Remote entry that ``entry_id`` or ``device_id`` names."""
    entry_id = msg.get("entry_id")
    if entry_id is None and (device_id := msg.get("device_id")):
        device = dr.async_get(hass).async_get(device_id)
        entry_id = next(
            (
                e
                for e in (device.config_entries if device else ())
                if (c := hass.config_entries.async_get_entry(e)) and c.domain == DOMAIN
            ),
            None,
        )
    entry = hass.config_entries.async_get_entry(entry_id) if entry_id else None
    if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
        return None
    return entry


def is_allowed(connection: websocket_api.ActiveConnection, entry: ConfigEntry, access: str) -> bool:
    """Whether the user of this connection may use a command of this access level."""
    if access == USER:
        return True
    user = connection.user
    if user is not None and user.is_admin:
        return True
    return access == ADMIN and bool(entry.options.get(CONF_OPEN_ADMIN, False))


def _wrap(spec: Command) -> websocket_api.WebSocketCommandHandler:
    @websocket_api.async_response
    async def handle(
        hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
    ) -> None:
        has_entry, has_device = "entry_id" in msg, "device_id" in msg
        if has_entry == has_device:
            connection.send_error(
                msg["id"],
                websocket_api.ERR_INVALID_FORMAT,
                "give exactly one of entry_id, device_id",
            )
            return
        entry = find_entry(hass, msg)
        if entry is None:
            connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "no such Kodi box")
            return
        if not is_allowed(connection, entry, spec.access):
            connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "administrators only")
            return
        try:
            await spec.handler(hass, connection, msg, entry)
        except KodiError as err:
            if isinstance(err, KodiAuthError):
                entry.async_start_reauth(hass)
            connection.send_error(msg["id"], err.code, err.message)

    return handle


def async_register_commands(hass: HomeAssistant) -> None:
    """Register every command once."""
    if hass.data.get(REGISTERED):
        return
    hass.data[REGISTERED] = True
    for spec in COMMANDS.values():
        schema = websocket_api.BASE_COMMAND_MESSAGE_SCHEMA.extend(
            {vol.Required("type"): spec.type, **TARGET, **spec.schema}
        )
        websocket_api.async_register_command(hass, spec.type, _wrap(spec), schema)


# --- commands --------------------------------------------------------------------------


@command("kodi_remote/subscribe")
async def subscribe(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Send the full `KodiState` now and after every change."""
    coordinator = coordinator_of(hass, entry)

    def send() -> None:
        state = sign_state_art(hass, entry.entry_id, coordinator.data.to_dict())
        connection.send_message(websocket_api.event_message(msg["id"], {"state": state}))

    remove_listener = coordinator.async_add_listener(send)
    release = coordinator.async_subscribe()

    def unsubscribe() -> None:
        remove_listener()
        release()

    connection.subscriptions[msg["id"]] = unsubscribe
    connection.send_result(msg["id"])
    send()


@command(
    "kodi_remote/control",
    {vol.Required("action"): vol.In(sorted(ACTIONS)), vol.Optional("value"): object},
)
async def control(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    entry: ConfigEntry,
) -> None:
    """Run one action of the fixed list."""
    coordinator = coordinator_of(hass, entry)
    try:
        await perform(coordinator.client, msg["action"], msg.get("value"))
    finally:
        coordinator.async_kick()
    connection.send_result(msg["id"], {})
