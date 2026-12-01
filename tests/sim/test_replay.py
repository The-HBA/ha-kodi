"""Answers from the recording: exact calls, state fallbacks, defaults, writes."""

from __future__ import annotations

import json
from typing import Any

import pytest

from tools.kodi_sim import DEFAULT_FIXTURES, KodiSim, RpcClient
from tools.kodi_sim.schema import ParamError
from tools.kodi_sim.store import FixtureStore, matches

STORE = FixtureStore(DEFAULT_FIXTURES)
# These are answered from the simulator's own state, not replayed.
DYNAMIC = {m for m in STORE.entries if m.split(".")[0] in ("Player", "Playlist", "XBMC", "GUI")}
DYNAMIC |= {"Application.GetProperties", "Settings.GetSettings", "Settings.GetSettingValue"}
REPLAYED = [
    pytest.param(e, id=f"{e.method}-{e.key[:40]}")
    for method, entries in sorted(STORE.entries.items())
    if method not in DYNAMIC
    for e in entries
    if e.state == "idle"
]


@pytest.mark.parametrize("entry", REPLAYED)
async def test_every_recorded_idle_call_is_replayed(kodi_client: RpcClient, entry: Any) -> None:
    answer = await kodi_client.reply(entry.method, entry.params or None)

    if entry.error:
        assert answer["error"]["code"] == entry.error["code"]
        assert answer["error"]["message"] == entry.error["message"]
    else:
        assert answer["result"] == entry.result


def test_every_recorded_success_fits_kodis_own_parameter_descriptions() -> None:
    assert STORE.schema is not None
    for entries in STORE.entries.values():
        for entry in entries:
            if not entry.error:
                STORE.schema.normalise(entry.method, entry.params)


def test_the_recorded_refusals_are_refused_by_the_descriptions_too() -> None:
    assert STORE.schema is not None
    albums = {"filter": {"field": "title", "operator": "contains", "value": "a"}}
    with pytest.raises(ParamError):
        STORE.schema.normalise("AudioLibrary.GetAlbums", albums)
    albums["filter"]["field"] = "album"
    STORE.schema.normalise("AudioLibrary.GetAlbums", albums)


async def test_a_call_with_other_parameters_gets_the_method_default(
    kodi_client: RpcClient,
) -> None:
    recorded = STORE.default("Addons.GetAddons", ["idle"])
    assert recorded is not None

    answer = await kodi_client.call("Addons.GetAddons", installed=True)

    assert answer == recorded.result


async def test_folders_are_found_by_path_and_paged(kodi_client: RpcClient) -> None:
    root = "plugin://plugin.video.jellyfin/"

    everything = await kodi_client.call("Files.GetDirectory", directory=root)
    page = await kodi_client.call(
        "Files.GetDirectory", directory=root, limits={"start": 2, "end": 5}
    )

    assert page["files"] == everything["files"][2:5]
    assert page["limits"]["start"] == 2
    assert page["limits"]["total"] == everything["limits"]["total"]


async def test_an_unrecorded_folder_is_refused_as_kodi_refuses_it(kodi_client: RpcClient) -> None:
    answer = await kodi_client.reply(
        "Files.GetDirectory", {"directory": "plugin://plugin.video.x/"}
    )

    assert answer["error"]["code"] == -32602


async def test_files_details_come_from_the_folders(kodi_client: RpcClient) -> None:
    listing = await kodi_client.call("Files.GetDirectory", directory="videodb://movies/titles/")
    file = listing["files"][0]["file"]

    details = await kodi_client.call("Files.GetFileDetails", file=file)

    assert details["filedetails"]["file"] == file


async def test_title_search_runs_over_the_recorded_library(kodi_client: RpcClient) -> None:
    search = {"filter": {"field": "title", "operator": "contains", "value": "ODYSSEY"}}

    answer = await kodi_client.call(
        "VideoLibrary.GetMovies",
        properties=["title", "year"],
        limits={"start": 0, "end": 10},
        **search,
    )

    titles = {m["title"] for m in answer["movies"]}
    assert "The Odyssey" in titles
    assert all("odyssey" in t.lower() for t in titles)
    assert answer["limits"]["total"] == len(answer["movies"])
    assert all(
        set(m) <= {"label", "movieid", "title", "year", "id", "type"} for m in answer["movies"]
    )


async def test_search_orders_pages_and_combines_rules(kodi_client: RpcClient) -> None:
    rule = {
        "or": [
            {"field": "title", "operator": "contains", "value": "the"},
            {"field": "tvshow", "operator": "contains", "value": "the"},
        ]
    }
    answer = await kodi_client.call(
        "VideoLibrary.GetEpisodes",
        filter=rule,
        sort={"method": "title", "order": "descending"},
        limits={"start": 1, "end": 3},
        properties=["title", "showtitle"],
    )
    nothing = await kodi_client.call(
        "AudioLibrary.GetAlbums",
        filter={"field": "album", "operator": "contains", "value": "zzqxj-none"},
    )

    assert len(answer["episodes"]) <= 2
    titles = [e["title"].casefold() for e in answer["episodes"]]
    assert titles == sorted(titles, reverse=True)
    assert nothing["limits"] == {"start": 0, "end": 0, "total": 0}
    assert "albums" in nothing


def test_filter_rules() -> None:
    item = {"title": "Dune", "playcount": 0, "resume": {"position": 5}, "showtitle": "Arrakis"}
    assert matches(item, {"field": "title", "operator": "startswith", "value": "du"})
    assert matches(item, {"field": "inprogress", "operator": "true", "value": ""})
    assert not matches(item, {"field": "title", "operator": "is", "value": "Dun"})
    assert matches(item, {"and": [{"field": "tvshow", "operator": "is", "value": "arrakis"}]})


async def test_details_come_from_the_recorded_lists(kodi_client: RpcClient) -> None:
    movie = await kodi_client.call(
        "VideoLibrary.GetMovieDetails", movieid=327, properties=["title"]
    )
    missing = await kodi_client.reply("VideoLibrary.GetMovieDetails", {"movieid": 424242})

    assert movie["moviedetails"]["title"] == "The Odyssey"
    assert missing["error"]["code"] == -32602


async def test_the_introspection_is_served(kodi_client: RpcClient) -> None:
    answer = await kodi_client.call("JSONRPC.Introspect")

    assert "Player.Open" in answer["methods"]


async def test_other_states_are_found_for_the_same_call(
    kodi_sim: KodiSim, kodi_client: RpcClient
) -> None:
    params = {"playerid": 1, "properties": ["speed"]}
    idle = await kodi_client.call("Player.GetProperties", **params)
    await kodi_client.call("Player.Open", item={"movieid": 268})
    playing = await kodi_client.call("Player.GetProperties", **params)

    assert (idle, playing) == ({"speed": 0}, {"speed": 1})
    # A recorded call that exists in several states is answered for the present state.
    states = {e.state for e in STORE.entries["Addons.GetAddons"]}
    assert {"idle", "playing-film"} <= states
    assert kodi_sim.states()[0] == "playing-film"


async def test_unrecorded_writes_are_checked_and_answered_ok(
    kodi_sim: KodiSim, kodi_client: RpcClient
) -> None:
    assert await kodi_client.call("VideoLibrary.Scan") == "OK"
    assert await kodi_client.call("Input.Up") == "OK"
    assert await kodi_client.call("GUI.ShowNotification", title="Hi", message="there") == "OK"

    bad = await kodi_client.reply("GUI.ShowNotification", {"title": "Hi"})

    assert bad["error"]["code"] == -32602
    assert [w.method for w in kodi_sim.writes] == [
        "VideoLibrary.Scan",
        "Input.Up",
        "GUI.ShowNotification",
    ]


async def test_writes_are_recorded_in_order_and_reads_are_not(
    kodi_sim: KodiSim, kodi_client: RpcClient
) -> None:
    await kodi_client.call("Application.GetProperties", properties=["volume"])
    await kodi_client.call("Application.SetVolume", volume=20)
    await kodi_client.call("Files.GetDirectory", directory="videodb://")
    await kodi_client.call("Application.SetMute", mute=True)
    await kodi_client.call("Input.Select")

    assert [(w.method, w.params) for w in kodi_sim.writes] == [
        ("Application.SetVolume", {"volume": 20}),
        ("Application.SetMute", {"mute": True}),
        ("Input.Select", {}),
    ]
    assert kodi_sim.writes_of("Application.SetMute") == [{"mute": True}]
    assert len(kodi_sim.calls) == 5
    assert json.dumps(kodi_sim.calls[0].params)


async def test_settings_follow_what_was_set(kodi_client: RpcClient) -> None:
    before = await kodi_client.call("Settings.GetSettingValue", setting="subtitles.languages")
    await kodi_client.call(
        "Settings.SetSettingValue", setting="subtitles.languages", value=["French"]
    )
    after = await kodi_client.call("Settings.GetSettingValue", setting="subtitles.languages")
    listed = await kodi_client.call("Settings.GetSettings", level="expert")
    await kodi_client.call("Settings.ResetSettingValue", setting="subtitles.languages")
    reset = await kodi_client.call("Settings.GetSettingValue", setting="subtitles.languages")
    unknown = await kodi_client.reply(
        "Settings.SetSettingValue", {"setting": "no.such.setting", "value": 1}
    )

    assert before == {"value": ["Arabic", "English"]}
    assert after == {"value": ["French"]}
    assert next(s for s in listed["settings"] if s["id"] == "subtitles.languages")["value"] == [
        "French"
    ]
    assert reset["value"] != ["French"]
    assert unknown["error"]["code"] == -32602
