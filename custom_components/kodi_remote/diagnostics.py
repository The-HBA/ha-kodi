"""Diagnostics: versions, permissions and reachability, with address and login redacted."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME

from .const import CONTRACT_VERSION
from .lib.exceptions import KodiError

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from . import KodiConfigEntry

TO_REDACT = {
    CONF_HOST,
    CONF_USERNAME,
    CONF_PASSWORD,
    "unique_id",
    "title",
    "uuid",
    "mac",
    "wake_mac",
    "wake_broadcast",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: KodiConfigEntry
) -> dict[str, Any]:
    """Return what helps a bug report and nothing that identifies the box."""
    client = entry.runtime_data
    live: dict[str, Any]
    try:
        major, minor, patch = await client.version()
        live = {
            "reachable": True,
            "jsonrpc_version": f"{major}.{minor}.{patch}",
            "kodi_version": await client.app_version(),
            "permissions": await client.permissions(),
        }
    except KodiError as err:
        live = {"reachable": False, "error": err.code}
    return async_redact_data(
        {
            "contract_version": CONTRACT_VERSION,
            "entry": {
                "title": entry.title,
                "unique_id": entry.unique_id,
                "data": dict(entry.data),
                "options": dict(entry.options),
            },
            "kodi": live,
            # Filled in by the websocket step (P2.S2).
            "websocket": {"checked": False},
        },
        TO_REDACT,
    )
