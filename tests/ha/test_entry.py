from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kodi_remote.const import DOMAIN


def data(sim, **extra):
    return {
        "host": sim.host,
        "port": sim.port,
        "ssl": False,
        "username": sim.username,
        "password": sim.password,
        "ws_port": 9090,
        **extra,
    }


async def test_setup_and_unload(hass, kodi_sim):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="mac-1", data=data(kodi_sim))
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.port == kodi_sim.port
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_unreachable_retries(hass, kodi_sim):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="mac-1", data=data(kodi_sim, port=1))
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_bad_login_starts_reauth(hass, kodi_sim):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="mac-1", data=data(kodi_sim, password="no"))
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert any(hass.config_entries.flow.async_progress_by_handler(DOMAIN))


async def test_an_entry_without_a_websocket_port_polls(hass, kodi_sim):
    """`ws_port: None` means no websocket: the box is polled only."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id="mac-1", data=data(kodi_sim, ws_port=None))
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert hass.data[DOMAIN][entry.entry_id]._push is None
    await hass.config_entries.async_unload(entry.entry_id)
