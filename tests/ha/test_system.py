"""`kodi_remote/system`: power and library maintenance against the simulator.

The simulator answers these calls "OK" and records them; it does not reboot or scan. The tests
check that exactly the one Kodi call of the contract was made. `System.GetProperties` is the
recorded answer of the owner's box: it can suspend, reboot and shut down, but not hibernate.
"""

from __future__ import annotations

import pytest

from .helpers import call

SYSTEM = "kodi_remote/system"


@pytest.fixture
async def ws(hass, hass_ws_client, kodi_entry):
    return await hass_ws_client(hass)


def writes(sim):
    return [w.method for w in sim.writes]


@pytest.mark.parametrize(
    ("action", "method"),
    [
        ("reboot", "System.Reboot"),
        ("shutdown", "System.Shutdown"),
        ("suspend", "System.Suspend"),
        ("quit", "Application.Quit"),
        ("scan_video", "VideoLibrary.Scan"),
        ("scan_music", "AudioLibrary.Scan"),
        ("clean_video", "VideoLibrary.Clean"),
        ("clean_music", "AudioLibrary.Clean"),
    ],
)
async def test_each_action_makes_exactly_its_kodi_call(ws, kodi_entry, kodi_sim, action, method):
    answer = await call(ws, kodi_entry, SYSTEM, action=action)
    assert answer["success"] is True, answer
    assert answer["result"] == {}
    assert writes(kodi_sim) == [method]


async def test_hibernate_answers_not_supported_when_the_box_cannot(ws, kodi_entry, kodi_sim):
    answer = await call(ws, kodi_entry, SYSTEM, action="hibernate")
    assert answer["error"]["code"] == "not_supported"
    assert writes(kodi_sim) == []


async def test_suspend_answers_not_supported_when_the_box_cannot(ws, kodi_entry, kodi_sim):
    kodi_sim.handlers["System.GetProperties"] = lambda _params: {
        "canshutdown": True,
        "cansuspend": False,
        "canhibernate": True,
        "canreboot": True,
    }
    suspend = await call(ws, kodi_entry, SYSTEM, action="suspend")
    assert suspend["error"]["code"] == "not_supported"
    assert writes(kodi_sim) == []
    hibernate = await call(ws, kodi_entry, SYSTEM, action="hibernate")
    assert hibernate["success"] is True
    assert writes(kodi_sim) == ["System.Hibernate"]


@pytest.mark.parametrize("fields", [{"action": "format_disk"}, {"action": 1}, {}])
async def test_unknown_actions_are_refused_before_kodi(ws, kodi_entry, kodi_sim, fields):
    answer = await call(ws, kodi_entry, SYSTEM, **fields)
    assert answer["error"]["code"] == "invalid_format"
    assert writes(kodi_sim) == []
