"""The Kodi Remote integration: search, browse and control Kodi from Home Assistant.

Contract version 1: the coordinator and the platforms arrive with the later build steps;
see docs/contracts.md for what each part will offer.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.const import Platform
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .coordinator import KodiCoordinator
from .entity import fetch_details
from .frontend import async_register_frontend
from .image_view import KodiImageView
from .lib.client import KodiClient
from .lib.exceptions import KodiAuthError, KodiError
from .services import async_register_services
from .websocket import HOME_STORE_VERSION, async_register_commands

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.typing import ConfigType

    type KodiConfigEntry = ConfigEntry[KodiClient]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS: list[Platform] = [
    Platform.BUTTON,
    Platform.MEDIA_PLAYER,
    Platform.NOTIFY,
    Platform.REMOTE,
    Platform.SELECT,
    Platform.SENSOR,
]


def client_from_data(hass: HomeAssistant, data: dict) -> KodiClient:
    """Build a client from config entry data (or flow input)."""
    return KodiClient(
        async_get_clientsession(hass),
        data["host"],
        data.get("port", 8080),
        ssl=data.get("ssl", False),
        username=data.get("username") or None,
        password=data.get("password") or None,
    )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the integration once, before any Kodi box is added."""
    hass.data.setdefault(DOMAIN, {})
    await async_register_frontend(hass)
    async_register_commands(hass)
    hass.http.register_view(KodiImageView())
    async_register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: KodiConfigEntry) -> bool:
    """Set up one Kodi box. Kodi being off is not an error: the entry retries."""
    client = client_from_data(hass, dict(entry.data))
    try:
        await client.version()
    except KodiAuthError as err:
        raise ConfigEntryAuthFailed from err
    except KodiError as err:
        raise ConfigEntryNotReady(str(err)) from err
    entry.runtime_data = client
    coordinator = KodiCoordinator(hass, entry, client)
    await coordinator.async_start()  # raises ConfigEntryAuthFailed when Kodi refuses the login
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    try:
        coordinator.details = await fetch_details(client)
        entry.async_on_unload(entry.add_update_listener(_reload))
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        await coordinator.async_stop()
        raise
    return True


async def _reload(hass: HomeAssistant, entry: KodiConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_entry(hass: HomeAssistant, entry: KodiConfigEntry) -> None:
    """Delete the saved dashboard home of a box that is removed."""
    await Store(hass, HOME_STORE_VERSION, f"{DOMAIN}.home.{entry.entry_id}").async_remove()


async def async_unload_entry(hass: HomeAssistant, entry: KodiConfigEntry) -> bool:
    """Unload one Kodi box."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded and (coordinator := hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)):
        await coordinator.async_stop()
    return unloaded
