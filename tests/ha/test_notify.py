"""The notify entity: a message on the TV."""

from __future__ import annotations

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
import pytest

from custom_components.kodi_remote.notify import MAX_MESSAGE, MAX_TITLE

from .helpers import entity_id, settle

NOTIFY = "notify"


@pytest.fixture
def eid(hass, kodi_entry):
    return entity_id(hass, kodi_entry, NOTIFY, "notify")


async def send(hass, eid, message, **data):
    await hass.services.async_call(
        NOTIFY, "send_message", {"entity_id": eid, "message": message, **data}, blocking=True
    )


def shown(sim):
    return [c.params for c in sim.calls if c.method == "GUI.ShowNotification"]


async def test_the_entity(hass, kodi_entry, eid):
    assert eid == "notify.test_kodi_notification"
    entry = er.async_get(hass).async_get(eid)
    assert entry.unique_id == f"{kodi_entry.unique_id}_notify"
    assert entry.translation_key == "notify"


async def test_a_message_with_the_default_title(hass, kodi_sim, eid):
    await send(hass, eid, "Dinner is ready")
    assert shown(kodi_sim) == [
        {"title": "Home Assistant", "message": "Dinner is ready", "displaytime": 5000}
    ]


async def test_a_message_with_a_title_and_a_new_line(hass, kodi_sim, eid):
    await send(hass, eid, " Line one\nline two ", title="Door")
    assert shown(kodi_sim) == [
        {"title": "Door", "message": "Line one\nline two", "displaytime": 5000}
    ]


async def test_a_blank_title_is_the_default(hass, kodi_sim, eid):
    await send(hass, eid, "x", title="   ")
    assert shown(kodi_sim)[0]["title"] == "Home Assistant"


@pytest.mark.parametrize(
    ("message", "title"),
    [
        ("", None),
        ("   ", None),
        ("a" * (MAX_MESSAGE + 1), None),
        ("a\x00b", None),
        ("a\x1b[31mb", None),
        ("a\rb", None),
        ("ok", "t" * (MAX_TITLE + 1)),
        ("ok", "bad\x07title"),
        ("$INFO[System.IPAddress]", None),
        ("ip $info[Network.IPAddress]", None),
        ("$LOCALIZE[31000]", None),
        ("$VAR[x]", None),
        ("$ESCINFO[x]", None),
        ("$ INFO [x]", None),
        ("ok", "$INFO[System.FriendlyName]"),
        ("a\x85b", None),
        ("a\u202eb", None),
        ("a\u200fb", None),
        ("ok", "t\u2066x"),
    ],
)
async def test_bad_text_is_refused_not_cut_short(hass, kodi_sim, eid, message, title):
    data = {} if title is None else {"title": title}
    with pytest.raises(HomeAssistantError):
        await send(hass, eid, message, **data)
    assert shown(kodi_sim) == []


async def test_a_dollar_that_is_no_label_function_is_fine(hass, kodi_sim, eid):
    await send(hass, eid, "Cost $5 [approx] and $INFO without bracket")
    assert len(shown(kodi_sim)) == 1


async def test_the_limits_themselves_are_fine(hass, kodi_sim, eid):
    await send(hass, eid, "m" * MAX_MESSAGE, title="t" * MAX_TITLE)
    assert len(shown(kodi_sim)) == 1


@pytest.mark.parametrize("bad", [1, None, ["a"], {"a": 1}, b"x"])
async def test_non_text_never_reaches_kodi(hass, kodi_sim, eid, bad):
    entity = hass.data["notify"].get_entity(eid)
    with pytest.raises(ServiceValidationError) as raised:
        await entity.async_send_message(bad)
    assert raised.value.translation_key == "invalid_format"
    with pytest.raises(ServiceValidationError):
        await entity.async_send_message("ok", title=bad if bad is not None else 5)
    assert shown(kodi_sim) == []


async def test_unavailable_while_kodi_is_off(hass, kodi_sim, eid):
    await kodi_sim.stop()
    await settle(lambda: hass.states.get(eid).state == "unavailable", timeout=15)
