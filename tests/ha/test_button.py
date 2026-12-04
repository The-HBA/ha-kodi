# ruff: noqa: PLR0917
"""The buttons: library maintenance and reboot, and who may press them."""

from __future__ import annotations

from homeassistant.components.button import ButtonDeviceClass
from homeassistant.const import ATTR_ENTITY_ID, EntityCategory
from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
import pytest

from custom_components.kodi_remote import sensor as sensor_module

from .conftest import setup_kodi
from .helpers import enable, entity_id, plain_user, settle

BUTTON = "button"
ACTIONS = {
    "scan_video": "VideoLibrary.Scan",
    "scan_music": "AudioLibrary.Scan",
    "clean_video": "VideoLibrary.Clean",
    "clean_music": "AudioLibrary.Clean",
    "reboot": "System.Reboot",
}


async def press(hass, eid, context=None):
    await hass.services.async_call(
        BUTTON, "press", {ATTR_ENTITY_ID: eid}, blocking=True, context=context
    )


async def test_ids_categories_and_device_class(hass, kodi_entry):
    registry = er.async_get(hass)
    for key in ACTIONS:
        eid = entity_id(hass, kodi_entry, BUTTON, key)
        entry = registry.async_get(eid)
        assert entry.unique_id == f"{kodi_entry.unique_id}_{key}"
        assert entry.translation_key == key
        assert entry.entity_category == EntityCategory.CONFIG
        assert entry.disabled_by is None
        expected = ButtonDeviceClass.RESTART if key == "reboot" else None
        assert hass.states.get(eid).attributes.get("device_class") == expected
    assert entity_id(hass, kodi_entry, BUTTON, "reboot") == "button.test_kodi_reboot"


@pytest.mark.parametrize(("key", "method"), list(ACTIONS.items()))
async def test_an_administrator_presses_every_button(
    hass, hass_admin_user, kodi_entry, kodi_sim, key, method
):
    await press(hass, entity_id(hass, kodi_entry, BUTTON, key), Context(user_id=hass_admin_user.id))
    assert [w.method for w in kodi_sim.writes] == [method]


@pytest.mark.parametrize("key", list(ACTIONS))
async def test_a_plain_user_cannot_press_any_button(hass, kodi_entry, kodi_sim, key):
    user = await plain_user(hass)
    with pytest.raises(ServiceValidationError) as raised:
        await press(hass, entity_id(hass, kodi_entry, BUTTON, key), Context(user_id=user.id))
    assert raised.value.translation_key == "unauthorized"
    assert kodi_sim.writes == []


async def test_an_automation_without_a_user_may_press(hass, kodi_entry, kodi_sim):
    await press(hass, entity_id(hass, kodi_entry, BUTTON, "reboot"))
    assert [w.method for w in kodi_sim.writes] == ["System.Reboot"]


async def test_open_admin_lets_a_plain_user_press(hass, kodi_sim):
    entry = await setup_kodi(hass, kodi_sim, open_admin=True)
    user = await plain_user(hass)
    await press(hass, entity_id(hass, entry, BUTTON, "reboot"), Context(user_id=user.id))
    await press(hass, entity_id(hass, entry, BUTTON, "clean_video"), Context(user_id=user.id))
    assert [w.method for w in kodi_sim.writes] == ["System.Reboot", "VideoLibrary.Clean"]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_an_inactive_administrator_is_not_one(hass, hass_admin_user, kodi_entry, kodi_sim):
    await hass.auth.async_update_user(hass_admin_user, is_active=False)
    with pytest.raises(ServiceValidationError):
        await press(
            hass,
            entity_id(hass, kodi_entry, BUTTON, "reboot"),
            Context(user_id=hass_admin_user.id),
        )
    assert kodi_sim.writes == []


async def test_unavailable_while_kodi_is_off(hass, kodi_entry, kodi_sim):
    eid = entity_id(hass, kodi_entry, BUTTON, "scan_video")
    await kodi_sim.stop()
    await settle(lambda: hass.states.get(eid).state == "unavailable", timeout=15)


async def test_a_scan_makes_the_counts_follow(hass, kodi_entry, kodi_sim, monkeypatch):
    monkeypatch.setattr(sensor_module, "SCAN_POLL", 0.01)
    await enable(hass, kodi_entry, "sensor", "movies")
    before = len([c for c in kodi_sim.calls if c.method == "VideoLibrary.GetMovies"])
    await press(hass, entity_id(hass, kodi_entry, BUTTON, "scan_video"))
    await settle(
        lambda: len([c for c in kodi_sim.calls if c.method == "VideoLibrary.GetMovies"]) > before
    )


async def test_reboot_does_not_start_a_count_watch(hass, kodi_entry, kodi_sim):
    await enable(hass, kodi_entry, "sensor", "movies")
    await press(hass, entity_id(hass, kodi_entry, BUTTON, "reboot"))
    assert hass.data[sensor_module.COUNTS_KEY][kodi_entry.entry_id]._watch is None
