"""The base entity of every Kodi platform, and what all of them share.

One device per Kodi box; unique id `<uuid>_<translation_key>`; availability from the coordinator.
Also here: how Kodi errors become Home Assistant errors, who the caller of an action is, and the
checks that keep non-administrators away from the box's file system and its power.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
import re
from typing import TYPE_CHECKING, Any, Final

from homeassistant.components.websocket_api import current_connection
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_OPEN_ADMIN,
    CONF_TURN_OFF_ACTION,
    CONF_WAKE_BROADCAST,
    CONF_WAKE_MAC,
    DOMAIN,
    ERROR_CODES,
)
from .lib.admin import SYSTEM_CALLS, Admin
from .lib.control import perform
from .lib.exceptions import KodiAuthError, KodiError, KodiRpcError
from .lib.library import INVALID_PARAMS, LibraryError, ref_is_system
from .lib.wol import DEFAULT_BROADCAST, DEFAULT_PORT, parse_mac, send_magic_packet
from .websocket import library_of

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import Context, HomeAssistant

    from .coordinator import KodiCoordinator
    from .lib.client import KodiClient
    from .lib.library import Library
    from .lib.models import MediaRef

EVENT_TURN_ON: Final = f"{DOMAIN}.turn_on"
EVENT_TURN_OFF: Final = f"{DOMAIN}.turn_off"

#: Error codes that mean "the input or the situation is wrong" (the rest are Kodi or network).
VALIDATION_CODES: Final = frozenset(
    {"invalid_format", "no_player", "not_playable", "not_found", "unauthorized", "not_supported"}
)

#: `Input.ExecuteAction` names that shut Kodi or the box down; administrators only, because the
#: same power is behind `kodi/system` (contracts C1).
POWER_ACTIONS: Final = frozenset(
    {
        "quit",
        "shutdown",
        "reboot",
        "restart",
        "reset",
        "powerdown",
        "suspend",
        "hibernate",
        "poweroff",
    }
)
ACTION_NAME: Final = re.compile(r"[a-z0-9_]{1,60}")


def ha_error(err: KodiError) -> HomeAssistantError:
    """Return the Home Assistant error for a Kodi error, with its translated message."""
    code = getattr(err, "code", "kodi_error")
    if code not in ERROR_CODES:
        code = "kodi_error"
    cls = ServiceValidationError if code in VALIDATION_CODES else HomeAssistantError
    return cls(
        translation_domain=DOMAIN,
        translation_key=code,
        translation_placeholders={"message": err.message},
    )


def refusal(code: str, message: str = "") -> ServiceValidationError:
    """Return the translated error for an input that is not allowed or not valid."""
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=code,
        translation_placeholders={"message": message or code},
    )


async def fetch_details(client: KodiClient) -> dict[str, str | None]:
    """Read the device model (the OS) and the Kodi version once; None for what Kodi won't say."""
    details: dict[str, str | None] = {"model": None, "sw_version": None}
    try:
        details["sw_version"] = await client.app_version()
        labels = await client.call("XBMC.GetInfoLabels", {"labels": ["System.OSVersionInfo"]})
        text = str((labels or {}).get("System.OSVersionInfo") or "").strip()
        # "CoreELEC (official): 21.2-Omega ..." gives "CoreELEC"; "Busy" means Kodi is not ready.
        name = re.split(r"[(:]", text, maxsplit=1)[0].strip()
        details["model"] = name if name and name != "Busy" else None
    except KodiError:
        pass
    return details


async def context_is_admin(hass: HomeAssistant, context: Context | None) -> bool | None:
    """Whether the user of a context is an administrator; None when no user is behind it."""
    if context is None or context.user_id is None:
        return None
    user = await hass.auth.async_get_user(context.user_id)
    return bool(user and user.is_active and user.is_admin)


class KodiEntity(CoordinatorEntity["KodiCoordinator"]):
    """What every entity of a Kodi box has in common."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: KodiCoordinator, entry: ConfigEntry, key: str) -> None:
        """Tie the entity to its box; ``key`` is the translation key."""
        super().__init__(coordinator)
        self.entry = entry
        uuid = entry.unique_id or entry.entry_id
        self._attr_translation_key = key
        # The player keeps the unique id of the built-in Kodi integration's player, so an
        # existing entry, its entity id and its automations carry over unchanged.
        self._attr_unique_id = uuid if key == "player" else f"{uuid}_{key}"
        details = coordinator.details
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, uuid)},
            manufacturer="Kodi",
            model=details.get("model"),
            sw_version=details.get("sw_version"),
            name=entry.data.get("name") or entry.title,
        )

    # --- shortcuts ---------------------------------------------------------------------

    @property
    def client(self) -> KodiClient:
        """The box's client."""
        return self.coordinator.client

    @property
    def library(self) -> Library:
        """The box's library (search, browse, play)."""
        return library_of(self.hass, self.entry)

    @asynccontextmanager
    async def guard(self, *, kick: bool = True) -> AsyncIterator[None]:
        """Turn Kodi errors into Home Assistant errors; refresh the state after a command."""
        try:
            yield
        except KodiError as err:
            if isinstance(err, KodiAuthError):
                self.entry.async_start_reauth(self.hass)
            raise ha_error(err) from err
        finally:
            if kick:
                self.coordinator.async_kick()

    # --- who is asking -----------------------------------------------------------------

    async def caller_is_admin(self) -> bool | None:
        """Whether the caller is an administrator; None for a call without a user (automation)."""
        connection = current_connection.get()
        if connection is not None:  # the media browser and anything started over a websocket
            return bool(connection.user and connection.user.is_admin)
        return await context_is_admin(self.hass, self._context)

    async def may_admin(self) -> bool:
        """Whether the caller may use what `open_admin` opens (system paths, power actions)."""
        admin = await self.caller_is_admin()
        return admin is None or admin or bool(self.entry.options.get(CONF_OPEN_ADMIN, False))

    async def require_admin(self) -> None:
        """Raise `unauthorized` unless the caller is an administrator (`open_admin` is no help)."""
        if await self.caller_is_admin() is False:
            raise refusal("unauthorized", "administrators only")

    async def check_system(self, *, system: bool) -> None:
        """Raise `unauthorized` when ``system`` is true and the caller may not use it."""
        if system and not await self.may_admin():
            raise refusal("unauthorized", "paths on the box's file system are for administrators")

    async def check_ref(self, ref: MediaRef) -> None:
        """Refuse a `file` or `path` on the box's file system to a user who may not use it."""
        await self.check_system(system=ref_is_system(ref))

    # --- shared actions ----------------------------------------------------------------

    async def async_turn_on(self) -> None:
        """Fire the device trigger; with a `wake_mac` option, also send a Wake-on-LAN packet.

        Kodi cannot be woken over JSON-RPC. The trigger lets an automation do it; the packet
        (optional, sent together with the trigger) wakes a box that supports Wake-on-LAN.
        """
        wake = self.entry.options.get(CONF_WAKE_MAC)
        self.hass.bus.async_fire(
            EVENT_TURN_ON, {"entity_id": self.entity_id}, context=self._context
        )
        mac = parse_mac(wake) if wake else None
        if mac is None:
            return
        broadcast = self.entry.options.get(CONF_WAKE_BROADCAST) or DEFAULT_BROADCAST
        try:
            await send_magic_packet(mac, broadcast, DEFAULT_PORT)
        except OSError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="wake_failed",
                translation_placeholders={"message": str(err) or type(err).__name__},
            ) from err

    async def async_turn_off(self) -> None:
        """Do what the option `turn_off_action` says, and fire the device trigger."""
        self.hass.bus.async_fire(
            EVENT_TURN_OFF, {"entity_id": self.entity_id}, context=self._context
        )
        action = self.entry.options.get(CONF_TURN_OFF_ACTION, "none")
        if action == "none":
            return
        if action not in SYSTEM_CALLS:
            raise refusal("invalid_format", f"unknown turn_off_action: {action}")
        async with self.guard():
            await Admin(self.client).system(action)

    async def control(self, action: str, value: Any = None) -> None:
        """Run one action of the fixed list (contracts C1, `control`)."""
        async with self.guard():
            await perform(self.client, action, value)

    async def check_action(self, name: Any) -> str:
        """Return the cleaned Kodi action name; refuse a bad one, or power for a plain user."""
        if not isinstance(name, str) or not ACTION_NAME.fullmatch(name.strip().casefold()):
            raise refusal("invalid_format", "an action name is lower-case letters and digits")
        name = name.strip().casefold()
        if name in POWER_ACTIONS and not await self.may_admin():
            raise refusal("unauthorized", f"{name} is for administrators")
        return name

    async def execute_action(self, name: Any) -> None:
        """Send one Kodi action name (`Input.ExecuteAction`); power actions are admin-only."""
        name = await self.check_action(name)
        async with self.guard():
            try:
                await self.client.call("Input.ExecuteAction", {"action": name})
            except KodiRpcError as err:
                if err.rpc_code == INVALID_PARAMS:  # Kodi knows no such action
                    raise LibraryError("invalid_format", f"unknown Kodi action: {name}") from err
                raise
