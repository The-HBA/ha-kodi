"""Home Assistant layer: the integration loads.

Config entry tests arrive with the config flow (step P2.S1).
"""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.kodi_remote.const import DOMAIN


async def test_component_sets_up(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    assert DOMAIN in hass.config.components
