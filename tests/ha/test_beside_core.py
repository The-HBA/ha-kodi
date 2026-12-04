"""This integration runs beside Home Assistant's built-in Kodi one (DECISIONS #21, #22).

Our domain is `kodi_remote`. An entry of the built-in `kodi` domain is never loaded, changed or
imported by us, and the two kinds of entry, device and entity never share an id.
"""

from __future__ import annotations

import ipaddress

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kodi_remote.const import DOMAIN
from tests.ha.conftest import setup_kodi


def core_entry(hass, sim):
    """An entry as the built-in integration makes it: no unique id, a `name` in its data."""
    entry = MockConfigEntry(
        domain="kodi",
        unique_id=None,
        title=sim.host,
        data={
            "host": sim.host,
            "port": sim.port,
            "ws_port": sim.ws_port,
            "username": sim.username,
            "password": sim.password,
            "ssl": False,
            "name": "Chambers Box",
        },
    )
    entry.add_to_hass(hass)
    return entry


def announcement(sim, uuid="announced-uuid"):
    address = ipaddress.ip_address(sim.host)
    return ZeroconfServiceInfo(
        ip_address=address,
        ip_addresses=[address],
        hostname="kodi.local.",
        name="Kodi._xbmc-jsonrpc-h._tcp.local.",
        port=sim.port,
        properties={"uuid": uuid},
        type="_xbmc-jsonrpc-h._tcp.local.",
    )


def test_our_domain_is_not_the_built_in_one():
    assert DOMAIN == "kodi_remote"


async def test_a_built_in_entry_is_never_loaded_or_changed(hass, kodi_sim):
    core = core_entry(hass, kodi_sim)
    before = (core.unique_id, dict(core.data), dict(core.options), core.title, core.version)
    ours = await setup_kodi(hass, kodi_sim)
    assert ours.state is ConfigEntryState.LOADED
    assert core.state is ConfigEntryState.NOT_LOADED  # we never set it up
    assert list(hass.data[DOMAIN]) == [ours.entry_id]  # our coordinators hold only our entry
    assert (core.unique_id, dict(core.data), dict(core.options), core.title, core.version) == before
    await hass.config_entries.async_unload(ours.entry_id)


async def test_the_two_entries_share_no_device_or_entity(hass, kodi_sim):
    core = core_entry(hass, kodi_sim)
    dev = dr.async_get(hass).async_get_or_create(
        config_entry_id=core.entry_id, identifiers={("kodi", core.entry_id)}, name="Chambers Box"
    )
    ent = er.async_get(hass)
    ent.async_get_or_create(
        "media_player", "kodi", core.entry_id, config_entry=core, device_id=dev.id
    )
    ours = await setup_kodi(hass, kodi_sim)
    ours_ids = {e.entity_id for e in er.async_entries_for_config_entry(ent, ours.entry_id)}
    core_ids = {e.entity_id for e in er.async_entries_for_config_entry(ent, core.entry_id)}
    assert ours_ids
    assert len(core_ids) == 1
    assert not ours_ids & core_ids
    assert all(e.platform == DOMAIN for e in er.async_entries_for_config_entry(ent, ours.entry_id))
    ours_devices = dr.async_entries_for_config_entry(dr.async_get(hass), ours.entry_id)
    assert ours_devices
    assert dev.id not in [d.id for d in ours_devices]
    assert all(("kodi", core.entry_id) not in d.identifiers for d in ours_devices)
    assert core.unique_id is None  # its ids are as they were
    await hass.config_entries.async_unload(ours.entry_id)


async def test_zeroconf_ignores_a_built_in_entry(hass, kodi_sim):
    """A built-in entry for the same box does not stop discovery here, and is left alone."""
    core = core_entry(hass, kodi_sim)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "zeroconf"}, data=announcement(kodi_sim)
    )
    assert result["type"] == "form"
    assert result["step_id"] == "zeroconf_confirm"
    assert core.unique_id is None


async def test_zeroconf_still_finds_our_own_entry(hass, kodi_sim):
    core = core_entry(hass, kodi_sim)
    ours = MockConfigEntry(
        domain=DOMAIN,
        unique_id="mac-1",
        data={
            "host": kodi_sim.host,
            "port": kodi_sim.port,
            "ssl": False,
            "username": "",
            "password": "",
        },
    )
    ours.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "zeroconf"}, data=announcement(kodi_sim)
    )
    assert result["type"] == "abort"
    assert result["reason"] == "already_configured"
    assert ours.unique_id == "announced-uuid"  # the manual entry adopts the announced id
    assert core.unique_id is None
