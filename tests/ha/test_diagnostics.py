from __future__ import annotations

import json
from unittest.mock import MagicMock

from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)

from custom_components.kodi_remote.const import DOMAIN
from custom_components.kodi_remote.diagnostics import async_get_config_entry_diagnostics
from custom_components.kodi_remote.lib.exceptions import KodiConnectionError


async def test_diagnostics(hass, hass_client, kodi_sim):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="mac-00005e005301",
        title="Living room box",
        data={
            "host": kodi_sim.host,
            "port": kodi_sim.port,
            "ssl": False,
            "username": kodi_sim.username,
            "password": kodi_sim.password,
            "ws_port": 9090,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    diag = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert diag["kodi"]["reachable"] is True
    assert diag["kodi"]["jsonrpc_version"] == "13.5.0"
    assert diag["kodi"]["kodi_version"] == "21.2"
    assert diag["kodi"]["permissions"]["ReadData"] is True
    assert diag["websocket"] == {"checked": False}
    assert diag["entry"]["data"]["port"] == kodi_sim.port
    text = json.dumps(diag)
    for secret in (
        kodi_sim.host,
        kodi_sim.username,
        kodi_sim.password,
        "00005e005301",
        "Living room",
    ):
        assert secret not in text
    assert diag["entry"]["data"]["host"] == "**REDACTED**"


async def test_diagnostics_when_kodi_is_off(hass, hass_client, kodi_sim):
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="mac-1", data={"host": kodi_sim.host, "port": kodi_sim.port}
    )
    entry.add_to_hass(hass)
    client = MagicMock()

    async def boom():
        raise KodiConnectionError("x")

    client.version = boom
    entry.runtime_data = client
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["kodi"] == {"reachable": False, "error": "kodi_unreachable"}


async def test_diagnostics_hide_the_wake_address(hass, hass_client, kodi_sim):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="mac-00005e005301",
        data={
            "host": kodi_sim.host,
            "port": kodi_sim.port,
            "ssl": False,
            "username": kodi_sim.username,
            "password": kodi_sim.password,
            "ws_port": 9090,
        },
        options={"wake_mac": "02:00:00:00:00:01", "wake_broadcast": "192.0.2.255"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    text = json.dumps(await get_diagnostics_for_config_entry(hass, hass_client, entry))
    assert "02:00:00:00:00:01" not in text
    assert "192.0.2.255" not in text
