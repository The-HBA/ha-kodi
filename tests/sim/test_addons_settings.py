"""The simulator's add-on and settings behaviour added for the admin commands (P2.S4).

Guesses: which category a setting sits in (from its id prefix), `broken`/`installed` of a
recorded add-on, and that enabling only flips the flag.
"""

from __future__ import annotations

import pytest

from tools.kodi_sim.client import RpcClient
from tools.kodi_sim.sim import KodiSim


async def test_unrecorded_settings_filters_narrow_the_expert_list(kodi_client: RpcClient) -> None:
    everything = await kodi_client.call("Settings.GetSettings", level="expert")
    basic = await kodi_client.call("Settings.GetSettings", level="basic")
    coreelec = await kodi_client.call(
        "Settings.GetSettings", level="expert", filter={"section": "system", "category": "coreelec"}
    )
    assert 0 < len(basic["settings"]) < len(everything["settings"])
    assert {s["level"] for s in basic["settings"]} == {"basic"}
    assert len(coreelec["settings"]) == 7
    assert all(s["id"].startswith("coreelec.") for s in coreelec["settings"])


async def test_addons_are_filtered_and_enabling_flips_the_flag(
    kodi_sim: KodiSim, kodi_client: RpcClient
) -> None:
    props = ["name", "enabled", "broken", "installed"]
    plain = await kodi_client.call("Addons.GetAddons", properties=props)
    video = await kodi_client.call("Addons.GetAddons", content="video", properties=props)
    assert 0 < len(video["addons"]) < len(plain["addons"])
    assert all(a["broken"] is False and a["installed"] is True for a in plain["addons"])
    await kodi_client.call("Addons.SetAddonEnabled", addonid="plugin.video.jellyfin", enabled=False)
    detail = await kodi_client.call(
        "Addons.GetAddonDetails", addonid="plugin.video.jellyfin", properties=props
    )
    assert detail["addon"]["enabled"] is False
    off = await kodi_client.call("Addons.GetAddons", enabled=False, properties=props)
    assert [a["addonid"] for a in off["addons"]] == ["plugin.video.jellyfin"]


async def test_an_unknown_addon_is_invalid_params(kodi_client: RpcClient) -> None:
    for method, params in (
        ("Addons.GetAddonDetails", {"addonid": "no.such", "properties": ["name"]}),
        ("Addons.SetAddonEnabled", {"addonid": "no.such", "enabled": True}),
    ):
        with pytest.raises(Exception) as caught:
            await kodi_client.call(method, **params)
        assert "32602" in str(caught.value) or "Invalid" in str(caught.value)
