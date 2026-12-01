"""`kodi_remote/addons/list`, `execute` and `enable` against the simulator.

The simulator answers add-on lists from the recording (the owner's box: Jellyfin, TMDb Helper,
the subtitle add-ons, ...). It keeps the enabled flag that `Addons.SetAddonEnabled` sets; real
Kodi also starts or stops the add-on's services, which is not simulated.
"""

from __future__ import annotations

import pytest

from .helpers import call

LIST, EXECUTE, ENABLE = ("kodi_remote/addons/" + n for n in ("list", "execute", "enable"))
JELLYFIN = "plugin.video.jellyfin"
SUBTITLES = "service.subtitles.opensubtitles"


@pytest.fixture
async def ws(hass, hass_ws_client, kodi_entry):
    return await hass_ws_client(hass)


async def addons(ws, entry, **fields):
    answer = await call(ws, entry, LIST, **fields)
    assert answer["success"] is True, answer
    return {a["id"]: a for a in answer["result"]["addons"]}


def addon_writes(sim):
    return [w for w in sim.writes if w.method.startswith("Addons.")]


async def test_list_has_type_content_version_state_and_a_signed_picture(ws, kodi_entry, kodi_sim):
    found = await addons(ws, kodi_entry)
    assert len(found) >= 50
    jellyfin = found[JELLYFIN]
    assert jellyfin["name"] == "Jellyfin"
    assert jellyfin["type"] == "xbmc.python.pluginsource"
    assert jellyfin["content"] == ["video", "audio", "image"]
    assert jellyfin["version"] == "2.2.0+py3"
    assert (jellyfin["enabled"], jellyfin["broken"], jellyfin["installed"]) == (True, False, True)
    assert jellyfin["thumb"].startswith("/api/kodi_remote/image/")
    assert jellyfin["path"] == "plugin://plugin.video.jellyfin/"
    assert found[SUBTITLES]["path"] is None
    assert addon_writes(kodi_sim) == []
    names = [a["name"].casefold() for a in found.values()]
    assert names == sorted(names)


@pytest.mark.parametrize(
    ("content", "check"),
    [
        ("video", lambda a: "video" in a["content"]),
        ("audio", lambda a: "audio" in a["content"]),
        ("executable", lambda a: "executable" in a["content"]),
        ("subtitle", lambda a: a["type"] == "xbmc.subtitle.module"),
    ],
)
async def test_list_by_content(ws, kodi_entry, content, check):
    found = await addons(ws, kodi_entry, content=content)
    assert found
    assert all(check(a) for a in found.values())
    everything = await addons(ws, kodi_entry, content="all")
    assert len(found) < len(everything)


async def test_list_includes_disabled_add_ons_and_rejects_an_unknown_content(
    ws, kodi_entry, kodi_sim
):
    kodi_sim.addon_enabled[SUBTITLES] = False
    found = await addons(ws, kodi_entry)
    assert found[SUBTITLES]["enabled"] is False
    bad = await call(ws, kodi_entry, LIST, content="games")
    assert bad["error"]["code"] == "invalid_format"


async def test_execute_runs_the_add_on_with_parameters(ws, kodi_entry, kodi_sim):
    answer = await call(
        ws, kodi_entry, EXECUTE, addon=JELLYFIN, params={"mode": "settings", "count": 3}
    )
    assert answer["success"] is True
    assert answer["result"] == {}
    assert [(w.method, w.params) for w in addon_writes(kodi_sim)] == [
        ("Addons.ExecuteAddon", {"addonid": JELLYFIN, "params": {"mode": "settings", "count": "3"}})
    ]


async def test_execute_takes_a_text_or_nothing(ws, kodi_entry, kodi_sim):
    await call(ws, kodi_entry, EXECUTE, addon=JELLYFIN, params="?mode=settings")
    await call(ws, kodi_entry, EXECUTE, addon=JELLYFIN)
    assert [w.params for w in addon_writes(kodi_sim)] == [
        {"addonid": JELLYFIN, "params": "?mode=settings"},
        {"addonid": JELLYFIN},
    ]


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"addon": "no.such.addon"}, "not_found"),
        ({"addon": "script.xbmcbackup"}, "not_found"),  # recorded: Kodi has no such add-on
        ({"addon": "bad id!"}, "invalid_format"),
        ({"addon": JELLYFIN, "params": ["a"]}, "invalid_format"),
        ({"addon": JELLYFIN, "params": {"a": ["b"]}}, "invalid_format"),
        ({"addon": JELLYFIN, "params": {"a": True}}, "invalid_format"),
        ({"addon": JELLYFIN, "params": {"": "x"}}, "invalid_format"),
        ({"addon": JELLYFIN, "params": "x" * 2001}, "invalid_format"),
        ({"addon": JELLYFIN, "params": {"a": "x" * 2001}}, "invalid_format"),
        ({"addon": JELLYFIN, "params": 5}, "invalid_format"),
        ({"addon": ""}, "invalid_format"),
        ({"addon": JELLYFIN + "\n"}, "invalid_format"),
        ({}, "invalid_format"),
    ],
)
async def test_execute_errors_never_reach_kodi(ws, kodi_entry, kodi_sim, fields, code):
    answer = await call(ws, kodi_entry, EXECUTE, **fields)
    assert answer["error"]["code"] == code
    assert [w for w in addon_writes(kodi_sim) if w.method == "Addons.ExecuteAddon"] == []


async def test_enable_and_disable_read_back(ws, kodi_entry, kodi_sim):
    off = await call(ws, kodi_entry, ENABLE, addon=SUBTITLES, enabled=False)
    assert off["result"] == {"enabled": False}
    assert (await addons(ws, kodi_entry))[SUBTITLES]["enabled"] is False
    on = await call(ws, kodi_entry, ENABLE, addon=SUBTITLES, enabled=True)
    assert on["result"] == {"enabled": True}
    assert [(w.method, w.params) for w in addon_writes(kodi_sim)] == [
        ("Addons.SetAddonEnabled", {"addonid": SUBTITLES, "enabled": False}),
        ("Addons.SetAddonEnabled", {"addonid": SUBTITLES, "enabled": True}),
    ]


@pytest.mark.parametrize(
    "fields",
    [
        {"addon": "no.such.addon", "enabled": True},
        {"addon": SUBTITLES, "enabled": "yes"},
        {"addon": SUBTITLES},
        {"enabled": True},
    ],
)
async def test_enable_errors_never_reach_kodi(ws, kodi_entry, kodi_sim, fields):
    answer = await call(ws, kodi_entry, ENABLE, **fields)
    assert answer["success"] is False
    assert answer["error"]["code"] in ("not_found", "invalid_format")
    assert addon_writes(kodi_sim) == []
