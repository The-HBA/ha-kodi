"""Fixtures for the Home Assistant level tests."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kodi_remote.const import DOMAIN
from tools.kodi_sim.pytest_plugin import kodi_client, kodi_sim  # noqa: F401


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load custom_components/kodi_remote in every test."""


async def setup_kodi(hass, sim, *, websocket=True, **options):
    """Set up one entry against a simulator; ``websocket`` False leaves port 9090 unused."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="mac-1",
        title="Test Kodi",
        data={
            "host": sim.host,
            "port": sim.port,
            "ssl": False,
            "username": sim.username,
            "password": sim.password,
            "ws_port": sim.ws_port,
        },
        options={"use_websocket": websocket, **options},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.fixture
async def kodi_entry(hass, kodi_sim):  # noqa: F811
    """A loaded entry with the websocket push on; unloaded after the test."""
    entry = await setup_kodi(hass, kodi_sim)
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)


@pytest.fixture
async def polling_entry(hass, kodi_sim):  # noqa: F811
    """A loaded entry that polls only (fast interval 0.5 s)."""
    entry = await setup_kodi(hass, kodi_sim, websocket=False, scan_interval_active=0.5)
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)
