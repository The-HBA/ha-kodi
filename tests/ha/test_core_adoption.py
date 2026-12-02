"""An entry made by Home Assistant's built-in Kodi integration loads here unchanged (DECISIONS #19).

The domain is `kodi` now, so the owner's existing entry, entity, device and automations carry
over. The built-in entry has no unique id, a `name` in its data, and uses its entry id for the
entity unique id and the device identifier.
"""

from __future__ import annotations

from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry


async def core_entry(hass, sim):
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
    # The built-in integration had registered the player under its entry id.
    ent = er.async_get(hass)
    dev = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("kodi", entry.entry_id)}, name="Chambers Box"
    )
    ent.async_get_or_create(
        "media_player",
        "kodi",
        entry.entry_id,
        config_entry=entry,
        device_id=dev.id,
        suggested_object_id="chambers_box",
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, dev


async def test_the_built_in_entry_loads_and_keeps_its_entity(hass, kodi_sim):
    entry, dev = await core_entry(hass, kodi_sim)
    assert hass.states.get("media_player.chambers_box") is not None
    found = er.async_get(hass).async_get_entity_id("media_player", "kodi", entry.entry_id)
    assert found == "media_player.chambers_box"  # the same entity, not a new one
    device = dr.async_get(hass).async_get(dev.id)
    assert device.name == "Chambers Box"
    assert entry.unique_id is None  # left alone: the device and entity ids hang on the entry id
    await hass.config_entries.async_unload(entry.entry_id)


async def test_the_old_script_still_works(hass, kodi_sim):
    """`kodi.call_method` aimed at the device, as the owner's script does."""
    entry, dev = await core_entry(hass, kodi_sim)
    await hass.services.async_call(
        "kodi",
        "call_method",
        {"method": "JSONRPC.Ping"},
        target={"device_id": dev.id},
        blocking=True,
    )
    await hass.config_entries.async_unload(entry.entry_id)
