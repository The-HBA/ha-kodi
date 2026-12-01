# ruff: noqa: ASYNC109
"""`kodi_remote/subtitles/search` and `/load` against the recorded subtitle add-ons."""

from __future__ import annotations

import pytest

from custom_components.kodi_remote.lib.library import Library

from .conftest import setup_kodi
from .helpers import call

SEARCH = "kodi_remote/subtitles/search"
LOAD = "kodi_remote/subtitles/load"
COM = "service.subtitles.opensubtitles-com"
DOWNLOAD = f"plugin://{COM}/?action=download&id=8370539&language=Arabic"
LANGUAGES = ["English", "Arabic"]


@pytest.fixture
async def ws(hass, hass_ws_client, kodi_entry):
    return await hass_ws_client(hass)


@pytest.fixture
async def playing(ws, kodi_entry, kodi_sim):
    answer = await call(ws, kodi_entry, "kodi_remote/play", item={"kind": "movie", "id": 268})
    assert answer["success"]
    return kodi_sim.player


async def test_search_needs_a_playing_video(ws, kodi_entry):
    answer = await call(ws, kodi_entry, SEARCH, languages=LANGUAGES)
    assert answer["error"]["code"] == "no_player"
    answer = await call(ws, kodi_entry, LOAD, download=DOWNLOAD)
    assert answer["error"]["code"] == "no_player"


async def test_search_reports_each_addon(ws, kodi_entry, kodi_sim, playing):
    kodi_sim.hang_seconds = 0.5
    answer = await call(
        ws, kodi_entry, SEARCH, languages=LANGUAGES, addons=[COM, "service.subtitles.subsceneplus"]
    )
    assert answer["success"] is True
    assert set(answer["result"]) == {"results", "addons"}
    by_addon = {a["addon"]: a for a in answer["result"]["addons"]}
    assert by_addon[COM]["status"] == "ok"
    assert by_addon[COM]["count"] == len(answer["result"]["results"]) == 11
    assert by_addon["service.subtitles.subsceneplus"]["status"] == "empty"
    first = answer["result"]["results"][0]
    assert set(first) == {
        "addon", "addon_name", "language", "language_code", "rating", "label", "download"
    }  # fmt: skip
    assert first["addon_name"] == "OpenSubtitles.com"


async def test_one_slow_addon_does_not_fail_the_command(
    ws, kodi_entry, kodi_sim, playing, monkeypatch
):
    kodi_sim.hang_seconds = 0.5
    real = Library.subtitles_search
    seen = []

    async def short(self, languages, addons, timeout):
        seen.append(timeout)
        return await real(self, languages, addons, 0.2)

    monkeypatch.setattr(Library, "subtitles_search", short)
    answer = await call(ws, kodi_entry, SEARCH, languages=LANGUAGES)
    assert answer["success"] is True
    by_addon = {a["addon"]: a for a in answer["result"]["addons"]}
    assert by_addon["service.subtitles.opensubtitles"]["status"] == "timeout"
    assert by_addon[COM]["status"] == "ok"
    assert seen == [15.0]  # the contract's default per add-on


async def test_the_timeout_comes_from_the_message_or_the_option(
    hass, hass_ws_client, kodi_sim, monkeypatch
):
    entry = await setup_kodi(hass, kodi_sim, subtitle_timeout=20)
    ws = await hass_ws_client(hass)
    seen = []

    async def spy(self, languages, addons, timeout):
        seen.append(timeout)
        return {"results": [], "addons": []}

    monkeypatch.setattr(Library, "subtitles_search", spy)
    await call(ws, entry, SEARCH)
    await call(ws, entry, SEARCH, timeout=7)
    assert seen == [20.0, 7.0]
    for bad in (4, 61, "x"):
        answer = await call(ws, entry, SEARCH, timeout=bad)
        assert answer["error"]["code"] == "invalid_format"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_unknown_addon_and_bad_languages(ws, kodi_entry, playing):
    answer = await call(ws, kodi_entry, SEARCH, addons=["service.subtitles.nope"])
    assert answer["error"]["code"] == "not_found"
    for languages in ([""], [5], "English"):
        answer = await call(ws, kodi_entry, SEARCH, languages=languages)
        assert answer["error"]["code"] == "invalid_format"


async def test_load_adds_the_subtitle_and_switches_to_it(ws, kodi_entry, kodi_sim, playing):
    before = len(playing.subtitles)
    await call(ws, kodi_entry, SEARCH, languages=LANGUAGES, addons=[COM])
    answer = await call(ws, kodi_entry, LOAD, download=DOWNLOAD)
    assert answer["success"] is True
    result = answer["result"]
    assert result["path"].endswith("/temp/TempSubtitle.23c885a4.arabic.srt")
    assert kodi_sim.writes_of("Player.AddSubtitle") == [{"playerid": 1, "subtitle": result["path"]}]
    assert len(playing.subtitles) == before + 1
    assert result["subtitle"] == playing.subtitle
    assert playing.subtitle_on is True
    assert playing.subtitles[-1]["name"].endswith("(External)")


@pytest.mark.parametrize(
    "download",
    [
        "/storage/.kodi/userdata/addon_data/x.srt",
        "plugin://plugin.video.jellyfin/?mode=reset",
        "plugin://service.subtitles.not-installed/?action=download",
        "http://example.invalid/x.srt",
    ],
)
async def test_load_only_takes_subtitle_addon_addresses(
    ws, kodi_entry, kodi_sim, playing, download
):
    answer = await call(ws, kodi_entry, LOAD, download=download)
    assert answer["error"]["code"] == "invalid_format"
    assert kodi_sim.writes_of("Player.AddSubtitle") == []


async def test_load_refuses_an_address_no_search_returned(ws, kodi_entry, kodi_sim, playing):
    answer = await call(
        ws, kodi_entry, LOAD, download=f"plugin://{COM}/?action=download&id=1&language=x"
    )
    assert answer["error"]["code"] == "invalid_format"
    assert kodi_sim.writes_of("Player.AddSubtitle") == []
    # After a search returned it, the same address is accepted.
    await call(ws, kodi_entry, SEARCH, languages=LANGUAGES, addons=[COM])
    assert (await call(ws, kodi_entry, LOAD, download=DOWNLOAD))["success"]


@pytest.mark.parametrize(("option", "expected"), [(20, 20.0), (3, 15.0), (99, 15.0), ("x", 15.0)])
async def test_a_bad_timeout_option_falls_back_to_the_default(  # noqa: PLR0917
    hass, hass_ws_client, kodi_sim, monkeypatch, option, expected
):
    entry = await setup_kodi(hass, kodi_sim, subtitle_timeout=option)
    ws = await hass_ws_client(hass)
    seen = []

    async def spy(self, languages, addons, timeout):
        seen.append(timeout)
        return {"results": [], "addons": []}

    monkeypatch.setattr(Library, "subtitles_search", spy)
    await call(ws, entry, SEARCH)
    assert seen == [expected]
    await hass.config_entries.async_unload(entry.entry_id)
