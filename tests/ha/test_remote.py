# ruff: noqa: PLR0917
"""The remote: keys, Kodi actions, repeats and who may send what."""

from __future__ import annotations

import time

from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
import pytest

from .helpers import entity_id, plain_user, settle

REMOTE = "remote"


@pytest.fixture
def rid(hass, kodi_entry):
    return entity_id(hass, kodi_entry, REMOTE, "remote")


async def send(hass, rid, command, context=None, **data):
    await hass.services.async_call(
        REMOTE,
        "send_command",
        {ATTR_ENTITY_ID: rid, "command": command, **data},
        blocking=True,
        context=context,
    )


async def test_on_while_kodi_answers(hass, rid, kodi_sim):
    assert rid == "remote.test_kodi_remote"
    assert hass.states.get(rid).state == "on"
    await kodi_sim.stop()
    await settle(lambda: hass.states.get(rid).state == "off", timeout=15)


@pytest.mark.parametrize(
    ("key", "method"),
    [
        ("up", "Input.Up"),
        ("down", "Input.Down"),
        ("left", "Input.Left"),
        ("right", "Input.Right"),
        ("select", "Input.Select"),
        ("back", "Input.Back"),
        ("home", "Input.Home"),
        ("info", "Input.Info"),
        ("menu", "Input.ContextMenu"),
        ("osd", "Input.ShowOSD"),
        ("volume_up", "Application.SetVolume"),
        ("volume_down", "Application.SetVolume"),
        ("mute", "Application.SetMute"),
        ("fullscreen", "GUI.SetFullscreen"),
    ],
)
async def test_navigation_and_volume_keys(hass, rid, kodi_sim, key, method):
    await send(hass, rid, key)
    assert [w.method for w in kodi_sim.writes] == [method]


@pytest.mark.parametrize(
    ("key", "method", "extra"),
    [
        ("play_pause", "Player.PlayPause", {}),
        ("stop", "Player.Stop", {}),
        ("next", "Player.GoTo", {"to": "next"}),
        ("previous", "Player.GoTo", {"to": "previous"}),
    ],
)
async def test_player_keys_act_on_the_player(hass, rid, kodi_sim, key, method, extra):
    await hass.services.async_call(
        "media_player",
        "play_media",
        {
            ATTR_ENTITY_ID: "media_player.test_kodi",
            "media_content_type": "movie",
            "media_content_id": "268",
        },
        blocking=True,
    )
    kodi_sim.writes.clear()
    await send(hass, rid, key)
    assert [w.method for w in kodi_sim.writes] == [method]
    assert all(kodi_sim.writes[0].params.get(k) == v for k, v in extra.items())


async def test_player_keys_without_a_player_say_no_player(hass, rid, kodi_sim):
    with pytest.raises(ServiceValidationError) as raised:
        await send(hass, rid, "play_pause")
    assert raised.value.translation_key == "no_player"
    assert kodi_sim.writes == []


async def test_other_commands_are_kodi_actions(hass, rid, kodi_sim):
    await send(hass, rid, ["screenshot", "togglewatched"])
    assert kodi_sim.writes_of("Input.ExecuteAction") == [
        {"action": "screenshot"},
        {"action": "togglewatched"},
    ]


async def test_an_unknown_action_is_invalid_format(hass, rid, kodi_sim):
    # Guess: real Kodi answers -32602 for a name outside its list, as the simulator does.
    with pytest.raises(ServiceValidationError) as raised:
        await send(hass, rid, "no_such_kodi_action")
    assert raised.value.translation_key == "invalid_format"


@pytest.mark.parametrize("name", ["", "a b", "x;y", "../etc", "a" * 61, "ü"])
async def test_odd_names_never_reach_kodi(hass, rid, kodi_sim, name):
    with pytest.raises(HomeAssistantError):
        await send(hass, rid, name)
    assert [w for w in kodi_sim.writes if w.method == "Input.ExecuteAction"] == []


async def test_a_bad_name_sends_nothing_of_the_sequence(hass, rid, kodi_sim):
    with pytest.raises(ServiceValidationError):
        await send(hass, rid, ["up", "down", "bad name"])
    assert kodi_sim.writes == []


async def test_repeats_and_the_delay(hass, rid, kodi_sim):
    started = time.monotonic()
    await send(hass, rid, ["up", "down"], num_repeats=3, delay_secs=0.1)
    took = time.monotonic() - started
    assert [w.method for w in kodi_sim.writes] == ["Input.Up", "Input.Down"] * 3
    assert 0.5 <= took < 3  # five gaps of 0.1 s, none after the last


@pytest.mark.parametrize(
    "extra",
    [{"num_repeats": 101}, {"num_repeats": 0}, {"delay_secs": 11}],
)
async def test_repeats_and_delay_are_bounded(hass, rid, kodi_sim, extra):
    with pytest.raises(HomeAssistantError):
        await send(hass, rid, "up", **extra)
    assert kodi_sim.writes == []


async def test_the_total_number_of_keys_is_bounded(hass, rid, kodi_sim):
    with pytest.raises(ServiceValidationError):
        await send(hass, rid, ["up"] * 3, num_repeats=100)
    assert kodi_sim.writes == []


POWER = ["quit", "shutdown", "reboot", "restart", "powerdown", "suspend", "hibernate", "reset"]


@pytest.mark.parametrize("name", [*POWER, "Quit", "SHUTDOWN", " reboot "])
async def test_power_actions_are_for_administrators(hass, rid, kodi_sim, name):
    user = await plain_user(hass)
    with pytest.raises(ServiceValidationError) as raised:
        await send(hass, rid, name, context=Context(user_id=user.id))
    assert raised.value.translation_key == "unauthorized"
    assert kodi_sim.writes == []
    # An automation (no user) gets as far as Kodi. Kodi 21's `Input.Action` list holds no power
    # action (checked in the recording), so Kodi refuses the name: nothing is written.
    with pytest.raises(ServiceValidationError) as raised:
        await send(hass, rid, name)
    assert raised.value.translation_key == "invalid_format"
    assert kodi_sim.writes == []


async def test_a_plain_user_may_send_ordinary_keys(hass, rid, kodi_sim):
    user = await plain_user(hass)
    await send(hass, rid, ["up", "screenshot"], context=Context(user_id=user.id))
    assert len(kodi_sim.writes) == 2


async def test_learn_and_delete_are_not_supported(hass, rid):
    for name in ("learn_command", "delete_command"):
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                REMOTE, name, {ATTR_ENTITY_ID: rid, "command": "x"}, blocking=True
            )


async def test_turn_on_and_off_behave_as_on_the_player(hass, rid, kodi_sim):
    on, off = [], []
    hass.bus.async_listen("kodi_remote.turn_on", on.append)
    hass.bus.async_listen("kodi_remote.turn_off", off.append)
    await hass.services.async_call(REMOTE, "turn_on", {ATTR_ENTITY_ID: rid}, blocking=True)
    await hass.services.async_call(REMOTE, "turn_off", {ATTR_ENTITY_ID: rid}, blocking=True)
    await hass.async_block_till_done()
    assert [e.data for e in on] == [{"entity_id": rid}]
    assert [e.data for e in off] == [{"entity_id": rid}]
    assert kodi_sim.writes == []  # turn_off_action is `none`


async def test_a_sequence_with_a_power_action_sends_nothing_for_a_plain_user(hass, rid, kodi_sim):
    user = await plain_user(hass)
    for sequence in (["up", "quit"], ["screenshot", "up", "shutdown"]):
        with pytest.raises(ServiceValidationError) as raised:
            await send(hass, rid, sequence, context=Context(user_id=user.id))
        assert raised.value.translation_key == "unauthorized"
        assert kodi_sim.writes == []


async def test_the_delays_have_a_total_cap(hass, rid, kodi_sim):
    with pytest.raises(ServiceValidationError) as raised:
        await send(hass, rid, ["up", "down"], num_repeats=10, delay_secs=5)  # 19 gaps of 5 s
    assert raised.value.translation_key == "invalid_format"
    assert "60" in str(raised.value)
    assert kodi_sim.writes == []
    await send(hass, rid, "up", num_repeats=3, delay_secs=0)  # no delay, no cap
    assert len(kodi_sim.writes) == 3
