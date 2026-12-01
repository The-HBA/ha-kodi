"""The player and the queues: each action and what later reads show."""

from __future__ import annotations

from typing import Any

import aiohttp
import pytest

from tools.kodi_sim import KodiSim, RpcClient, StartSequence

FILM = {"movieid": 268}
ADDON = {"file": "plugin://plugin.video.jellyfin/?id=item-0628&mode=play&server=None"}
ALL = [
    "speed",
    "time",
    "totaltime",
    "percentage",
    "currentaudiostream",
    "currentsubtitle",
    "subtitleenabled",
    "audiostreams",
    "subtitles",
    "repeat",
    "shuffled",
    "position",
    "type",
    "playlistid",
]
TECH = ["VideoPlayer.HdrType", "VideoPlayer.VideoResolution", "Player.Process(videodecoder)"]


async def props(client: RpcClient, *names: str) -> dict[str, Any]:
    return await client.call("Player.GetProperties", playerid=1, properties=names or ALL)


async def test_nothing_plays_at_first(kodi_client: RpcClient) -> None:
    assert await kodi_client.call("Player.GetActivePlayers") == []
    assert (await props(kodi_client))["speed"] == 0
    assert await kodi_client.call("Player.GetItem", playerid=1) == {
        "item": {"label": "", "type": "unknown"}
    }
    assert await kodi_client.call("XBMC.GetInfoBooleans", booleans=["Player.HasMedia"]) == {
        "Player.HasMedia": False
    }
    for method in ("Player.PlayPause", "Player.Stop"):
        answer = await kodi_client.reply(method, {"playerid": 1})
        assert answer["error"]["code"] == -32100


async def test_open_a_library_film(kodi_sim: KodiSim, kodi_client: RpcClient) -> None:
    assert await kodi_client.call("Player.Open", item=FILM) == "OK"

    assert await kodi_client.call("Player.GetActivePlayers") == [
        {"playerid": 1, "playertype": "internal", "type": "video"}
    ]
    state = await props(kodi_client)
    assert state["speed"] == 1
    assert state["type"] == "video"
    assert state["position"] == 0
    assert state["currentaudiostream"]["index"] == 0
    assert len(state["audiostreams"]) == 2
    assert state["subtitleenabled"] is False
    item = (await kodi_client.call("Player.GetItem", playerid=1, properties=["title", "file"]))[
        "item"
    ]
    assert (item["id"], item["type"], item["title"]) == (268, "movie", "Five Nights at Freddy's")
    assert "plot" not in item
    window = await kodi_client.call("GUI.GetProperties", properties=["currentwindow", "fullscreen"])
    assert window == {
        "currentwindow": {"id": 12005, "label": "Fullscreen video"},
        "fullscreen": True,
    }
    assert kodi_sim.writes_of("Player.Open") == [{"item": FILM}]


async def test_open_an_addon_item_by_file(kodi_client: RpcClient) -> None:
    await kodi_client.call("Player.Open", item=ADDON)

    item = (await kodi_client.call("Player.GetItem", playerid=1, properties=["file"]))["item"]
    assert item["type"] == "unknown"
    assert "id" not in item
    state = await props(kodi_client)
    assert state["subtitles"] == []
    assert state["currentsubtitle"] == {}
    assert len(state["audiostreams"]) == 1


async def test_open_errors(kodi_client: RpcClient) -> None:
    unknown = await kodi_client.reply("Player.Open", {"item": {"movieid": 424242}})
    assert unknown["error"]["code"] == -32100
    missing = await kodi_client.reply("Player.Open", {"item": {"directory": "plugin://none/"}})
    assert missing["error"]["code"] == -32100
    assert await kodi_client.call("Player.GetActivePlayers") == []


async def test_the_info_labels_follow_the_player(kodi_client: RpcClient) -> None:
    before = await kodi_client.call("XBMC.GetInfoLabels", labels=[*TECH, "Player.TimeRemaining"])
    assert set(before.values()) == {""}  # nothing was ever played

    await kodi_client.call("Player.Open", item=FILM)
    film = await kodi_client.call("XBMC.GetInfoLabels", labels=[*TECH, "VideoPlayer.Title"])
    await kodi_client.call("Player.Open", item=ADDON)
    addon = await kodi_client.call("XBMC.GetInfoLabels", labels=TECH)

    assert film["Player.Process(videodecoder)"] == "am-h265"
    assert film["VideoPlayer.Title"] == "Five Nights at Freddy's"
    assert addon["VideoPlayer.VideoResolution"] != film["VideoPlayer.VideoResolution"]
    names = await kodi_client.call("XBMC.GetInfoLabels", labels=["System.FriendlyName"])
    assert names == {"System.FriendlyName": "Kodi (kodi-box)"}


async def test_the_labels_keep_the_last_items_values_after_stop(kodi_client: RpcClient) -> None:
    labels = [*TECH, "VideoPlayer.Title", "VideoPlayer.AudioCodec", "Player.TimeRemaining"]
    await kodi_client.call("Player.Open", item=FILM)
    playing = await kodi_client.call("XBMC.GetInfoLabels", labels=labels)
    await kodi_client.call("Player.Stop", playerid=1)

    stopped = await kodi_client.call("XBMC.GetInfoLabels", labels=labels)

    # As on the box: the video labels stay, the clock and the decoder labels reset.
    assert stopped["VideoPlayer.HdrType"] == playing["VideoPlayer.HdrType"] != ""
    assert stopped["VideoPlayer.Title"] == "Five Nights at Freddy's"
    assert stopped["VideoPlayer.AudioCodec"] == playing["VideoPlayer.AudioCodec"]
    assert stopped["Player.TimeRemaining"] == ""
    assert stopped["Player.Process(videodecoder)"] == "unknown"
    # The real player state does not keep anything.
    assert await kodi_client.call("Player.GetActivePlayers") == []
    assert await kodi_client.call("Player.GetItem", playerid=1) == {
        "item": {"label": "", "type": "unknown"}
    }
    assert (await props(kodi_client, "speed", "audiostreams")) == {"speed": 0, "audiostreams": []}
    assert await kodi_client.call("XBMC.GetInfoBooleans", booleans=["Player.HasMedia"]) == {
        "Player.HasMedia": False
    }
    # A later item replaces the snapshot.
    await kodi_client.call("Player.Open", item=ADDON)
    await kodi_client.call("Player.Stop", playerid=1)
    again = await kodi_client.call("XBMC.GetInfoLabels", labels=["VideoPlayer.VideoResolution"])
    assert again["VideoPlayer.VideoResolution"] != playing["VideoPlayer.VideoResolution"]


async def test_the_booleans_follow_the_player(kodi_sim: KodiSim, kodi_client: RpcClient) -> None:
    names = ["Player.Playing", "Player.Paused", "Player.HasMedia", "Player.Caching"]
    await kodi_client.call("Player.Open", item=FILM)
    playing = await kodi_client.call("XBMC.GetInfoBooleans", booleans=names)
    kodi_sim.caching = True
    buffering = await kodi_client.call("XBMC.GetInfoBooleans", booleans=["Player.Caching"])
    kodi_sim.caching = False
    await kodi_client.call("Player.PlayPause", playerid=1)
    paused = await kodi_client.call("XBMC.GetInfoBooleans", booleans=names)

    assert playing == {
        "Player.Playing": True,
        "Player.Paused": False,
        "Player.HasMedia": True,
        "Player.Caching": False,
    }
    assert buffering == {"Player.Caching": True}
    assert (paused["Player.Playing"], paused["Player.Paused"]) == (False, True)


async def test_play_pause_and_speed(kodi_client: RpcClient) -> None:
    await kodi_client.call("Player.Open", item=FILM)

    assert await kodi_client.call("Player.PlayPause", playerid=1) == {"speed": 0}
    assert (await props(kodi_client, "speed"))["speed"] == 0
    assert await kodi_client.call("Player.PlayPause", playerid=1, play=True) == {"speed": 1}
    assert await kodi_client.call("Player.PlayPause", playerid=1, play=False) == {"speed": 0}
    assert await kodi_client.call("Player.SetSpeed", playerid=1, speed=2) == {"speed": 2}
    assert await kodi_client.call("Player.SetSpeed", playerid=1, speed="decrement") == {"speed": 1}
    assert (await props(kodi_client, "speed"))["speed"] == 1


async def test_the_position_moves_with_time(kodi_sim: KodiSim, kodi_client: RpcClient) -> None:
    await kodi_client.call("Player.Open", item=FILM)
    kodi_sim.advance(100)

    state = await props(kodi_client, "time", "percentage")
    assert (state["time"]["minutes"], state["time"]["seconds"]) == (1, 40)

    await kodi_client.call("Player.PlayPause", playerid=1)
    kodi_sim.advance(500)
    assert (await props(kodi_client, "time"))["time"]["minutes"] == 1
    await kodi_client.call("Player.SetSpeed", playerid=1, speed=2)
    kodi_sim.advance(10)
    time = (await props(kodi_client, "time"))["time"]
    assert (time["minutes"], time["seconds"]) == (2, 0)


async def test_seek(kodi_sim: KodiSim, kodi_client: RpcClient) -> None:
    await kodi_client.call("Player.Open", item=FILM)
    await kodi_client.call("Player.PlayPause", playerid=1)  # paused: the clock stands still
    total = (await props(kodi_client, "totaltime"))["totaltime"]
    seconds = total["hours"] * 3600 + total["minutes"] * 60 + total["seconds"]

    async def position() -> float:
        time = (await props(kodi_client, "time"))["time"]
        return time["hours"] * 3600 + time["minutes"] * 60 + time["seconds"]

    value = {"time": {"hours": 0, "minutes": 2, "seconds": 5, "milliseconds": 0}}
    answer = await kodi_client.call("Player.Seek", playerid=1, value=value)
    assert answer["time"] == {"hours": 0, "milliseconds": 0, "minutes": 2, "seconds": 5}
    assert answer["totaltime"] == total
    assert await position() == 125

    await kodi_client.call("Player.Seek", playerid=1, value={"percentage": 50})
    assert abs(await position() - seconds / 2) < 1
    await kodi_client.call("Player.Seek", playerid=1, value={"seconds": -60})
    assert abs(await position() - (seconds / 2 - 60)) < 1
    before = await position()
    await kodi_client.call("Player.Seek", playerid=1, value={"step": "bigforward"})
    assert abs(await position() - (before + 600)) < 1
    await kodi_client.call("Player.Seek", playerid=1, value={"seconds": -99999})
    assert await position() == 0
    await kodi_client.call("Player.Seek", playerid=1, value={"seconds": 99999999})
    assert await position() == seconds


async def test_audio_streams(kodi_client: RpcClient) -> None:
    await kodi_client.call("Player.Open", item=FILM)
    streams = (await props(kodi_client, "audiostreams"))["audiostreams"]
    other = streams[1]["index"]

    assert await kodi_client.call("Player.SetAudioStream", playerid=1, stream=other) == "OK"
    assert (await props(kodi_client, "currentaudiostream"))["currentaudiostream"]["index"] == other
    await kodi_client.call("Player.SetAudioStream", playerid=1, stream="next")
    assert (await props(kodi_client, "currentaudiostream"))["currentaudiostream"]["index"] == 0
    await kodi_client.call("Player.SetAudioStream", playerid=1, stream="previous")
    assert (await props(kodi_client, "currentaudiostream"))["currentaudiostream"]["index"] == other
    bad = await kodi_client.reply("Player.SetAudioStream", {"playerid": 1, "stream": 99})
    assert bad["error"]["code"] == -32602


async def test_subtitles(kodi_client: RpcClient) -> None:
    await kodi_client.call("Player.Open", item=FILM)

    async def subtitle() -> tuple[int | None, bool]:
        state = await props(kodi_client, "currentsubtitle", "subtitleenabled")
        return state["currentsubtitle"].get("index"), state["subtitleenabled"]

    assert await subtitle() == (0, False)
    await kodi_client.call("Player.SetSubtitle", playerid=1, subtitle="on")
    assert await subtitle() == (0, True)
    await kodi_client.call("Player.SetSubtitle", playerid=1, subtitle="off")
    assert await subtitle() == (0, False)
    await kodi_client.call("Player.SetSubtitle", playerid=1, subtitle=2, enable=True)
    assert await subtitle() == (2, True)
    await kodi_client.call("Player.SetSubtitle", playerid=1, subtitle=1)
    assert await subtitle() == (1, True)
    await kodi_client.call("Player.SetSubtitle", playerid=1, subtitle="next")
    assert (await subtitle())[0] == 2
    await kodi_client.call("Player.SetSubtitle", playerid=1, subtitle="previous")
    assert (await subtitle())[0] == 1
    bad = await kodi_client.reply("Player.SetSubtitle", {"playerid": 1, "subtitle": 99})
    assert bad["error"]["code"] == -32602


async def test_an_added_subtitle_is_loaded_and_switched_on(kodi_client: RpcClient) -> None:
    await kodi_client.call("Player.Open", item=FILM)
    before = (await props(kodi_client, "subtitles"))["subtitles"]
    path = "/storage/.kodi/userdata/addon_data/x/temp/TempSubtitle.abc.arabic.srt"

    await kodi_client.call("Player.AddSubtitle", playerid=1, subtitle=path)

    state = await props(kodi_client, "subtitles", "currentsubtitle", "subtitleenabled")
    assert len(state["subtitles"]) == len(before) + 1
    assert state["currentsubtitle"]["index"] == len(before)
    assert state["currentsubtitle"]["name"] == "TempSubtitle.abc.arabic (External)"
    assert state["subtitleenabled"] is True


async def test_repeat_shuffle_and_the_view(kodi_client: RpcClient) -> None:
    await kodi_client.call("Player.Open", item=FILM)

    await kodi_client.call("Player.SetRepeat", playerid=1, repeat="cycle")
    await kodi_client.call("Player.SetShuffle", playerid=1, shuffle="toggle")
    await kodi_client.call("Player.SetAudioDelay", playerid=1, offset=0.5)
    await kodi_client.call("Player.SetViewMode", viewmode="zoom")

    state = await props(kodi_client, "repeat", "shuffled")
    assert state == {"repeat": "one", "shuffled": True}
    assert await kodi_client.call("Player.GetAudioDelay") == {"offset": 0.5}
    assert (await kodi_client.call("Player.GetViewMode"))["viewmode"] == "zoom"
    await kodi_client.call("Player.SetAudioDelay", playerid=1, offset="increment")
    assert await kodi_client.call("Player.GetAudioDelay") == {"offset": 0.525}


async def test_stop(kodi_sim: KodiSim, kodi_client: RpcClient) -> None:
    await kodi_client.call("Player.Open", item=FILM)

    assert await kodi_client.call("Player.Stop", playerid=1) == "OK"

    assert await kodi_client.call("Player.GetActivePlayers") == []
    assert (await props(kodi_client, "speed"))["speed"] == 0
    window = await kodi_client.call("GUI.GetProperties", properties=["currentwindow", "fullscreen"])
    assert window["currentwindow"]["id"] == 10000
    assert window["fullscreen"] is False
    assert [w.method for w in kodi_sim.writes] == ["Player.Open", "Player.Stop"]


async def test_opening_a_new_item_replaces_the_old_one(kodi_client: RpcClient) -> None:
    await kodi_client.call("Player.Open", item=FILM)
    await kodi_client.call("Player.Open", item=ADDON)

    items = await kodi_client.call("Playlist.GetItems", playlistid=1, properties=["file"])

    assert items["limits"]["total"] == 1
    assert items["items"][0]["file"] == ADDON["file"]


# --- Queues ------------------------------------------------------------------------------


async def queue(client: RpcClient) -> list[str]:
    answer = await client.call("Playlist.GetItems", playlistid=1, properties=["title"])
    return [i["title"] or i["label"] for i in answer.get("items", [])]


async def test_the_queue_is_empty_at_first(kodi_client: RpcClient) -> None:
    answer = await kodi_client.call("Playlist.GetItems", playlistid=1, properties=["title"])

    assert answer == {"limits": {"start": 0, "end": 0, "total": 0}}
    assert len(await kodi_client.call("Playlist.GetPlaylists")) == 3


async def test_add_insert_remove_swap_clear(kodi_sim: KodiSim, kodi_client: RpcClient) -> None:
    for movie in (1, 327, 268):
        await kodi_client.call("Playlist.Add", playlistid=1, item={"movieid": movie})
    assert await queue(kodi_client) == [
        "2001: A Space Odyssey",
        "The Odyssey",
        "Five Nights at Freddy's",
    ]
    assert await kodi_client.call("Player.GetActivePlayers") == []  # adding does not start it

    await kodi_client.call("Playlist.Insert", playlistid=1, position=1, item={"movieid": 249})
    assert (await queue(kodi_client))[1] == "1917"
    await kodi_client.call("Playlist.Swap", playlistid=1, position1=0, position2=3)
    assert (await queue(kodi_client))[0] == "Five Nights at Freddy's"
    await kodi_client.call("Playlist.Remove", playlistid=1, position=1)
    assert len(await queue(kodi_client)) == 3
    page = await kodi_client.call(
        "Playlist.GetItems", playlistid=1, properties=["title"], limits={"start": 1, "end": 2}
    )
    assert page["limits"] == {"start": 1, "end": 2, "total": 3}
    assert len(page["items"]) == 1

    out_of_range = await kodi_client.reply("Playlist.Remove", {"playlistid": 1, "position": 9})
    assert out_of_range["error"]["code"] == -32602
    await kodi_client.call("Playlist.Clear", playlistid=1)
    assert await queue(kodi_client) == []
    assert [w.method for w in kodi_sim.writes] == [
        *["Playlist.Add"] * 3,
        "Playlist.Insert",
        "Playlist.Swap",
        "Playlist.Remove",
        "Playlist.Remove",
        "Playlist.Clear",
    ]


async def test_go_to_plays_the_item_at_that_place(kodi_client: RpcClient) -> None:
    await kodi_client.call("Player.Open", item=FILM)
    await kodi_client.call("Playlist.Add", playlistid=1, item={"movieid": 327})
    await kodi_client.call("Playlist.Add", playlistid=1, item={"movieid": 1})

    await kodi_client.call("Player.GoTo", playerid=1, to="next")
    title = (await kodi_client.call("Player.GetItem", playerid=1, properties=["title"]))["item"]
    assert title["title"] == "The Odyssey"
    assert (await props(kodi_client, "position"))["position"] == 1
    await kodi_client.call("Player.GoTo", playerid=1, to=2)
    assert (await props(kodi_client, "position"))["position"] == 2
    await kodi_client.call("Player.GoTo", playerid=1, to="next")  # the last one: Kodi ignores it
    assert (await props(kodi_client, "position"))["position"] == 2
    await kodi_client.call("Player.GoTo", playerid=1, to="previous")
    assert (await props(kodi_client, "position"))["position"] == 1


async def test_a_queue_starts_with_open_playlist(kodi_client: RpcClient) -> None:
    await kodi_client.call("Playlist.Add", playlistid=1, item={"movieid": 1})
    await kodi_client.call("Playlist.Add", playlistid=1, item={"movieid": 327})

    await kodi_client.call("Player.Open", item={"playlistid": 1, "position": 1})

    item = (await kodi_client.call("Player.GetItem", playerid=1, properties=["title"]))["item"]
    assert item["title"] == "The Odyssey"
    assert len((await kodi_client.call("Playlist.GetItems", playlistid=1))["items"]) == 2


async def test_a_folder_is_played_file_by_file(kodi_client: RpcClient) -> None:
    await kodi_client.call("Player.Open", item={"directory": "videodb://movies/sets/1/?setid=1"})

    items = await kodi_client.call("Playlist.GetItems", playlistid=1, properties=["title"])

    assert items["limits"]["total"] == 2


async def test_resume_starts_where_it_stopped(
    kodi_sim: KodiSim, kodi_client: RpcClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    film = {
        "id": 9,
        "type": "movie",
        "label": "Half seen",
        "title": "Half seen",
        "runtime": 6000,
        "resume": {"position": 1840.0, "total": 6000.0},
    }
    monkeypatch.setattr(kodi_sim, "find_item", lambda _kind, _number: film)

    await kodi_client.call("Player.Open", item={"movieid": 9}, options={"resume": True})
    resumed = (await props(kodi_client, "time"))["time"]
    await kodi_client.call("Player.Open", item={"movieid": 9}, options={"resume": False})
    restarted = (await props(kodi_client, "time"))["time"]

    assert (resumed["minutes"], resumed["seconds"]) == (30, 40)
    assert (restarted["minutes"], restarted["seconds"]) == (0, 0)


# --- Volume ------------------------------------------------------------------------------


async def test_volume_and_mute(kodi_client: RpcClient) -> None:
    async def volume() -> dict[str, Any]:
        return await kodi_client.call("Application.GetProperties", properties=["volume", "muted"])

    assert await volume() == {"volume": 100, "muted": False}
    assert await kodi_client.call("Application.SetVolume", volume=35) == 35
    assert await kodi_client.call("Application.SetVolume", volume="increment") == 36
    assert await kodi_client.call("Application.SetVolume", volume="decrement") == 35
    assert await kodi_client.call("Application.SetMute", mute=True) is True
    assert await volume() == {"volume": 35, "muted": True}
    assert await kodi_client.call("Application.SetMute", mute="toggle") is False
    assert await volume() == {"volume": 35, "muted": False}


# --- Windows -----------------------------------------------------------------------------


async def test_windows(kodi_client: RpcClient) -> None:
    async def window() -> int:
        answer = await kodi_client.call("GUI.GetProperties", properties=["currentwindow"])
        return answer["currentwindow"]["id"]

    assert await window() == 10000
    await kodi_client.call("GUI.ActivateWindow", window="videos", parameters=["videodb://movies/"])
    assert await window() == 10025
    await kodi_client.call("Input.Home")
    assert await window() == 10000
    await kodi_client.call("Player.Open", item=FILM)
    await kodi_client.call("Input.Home")
    assert await window() == 10000
    assert await kodi_client.call("GUI.SetFullscreen", fullscreen=True) is True
    assert await window() == 12005
    assert await kodi_client.call("GUI.SetFullscreen", fullscreen="toggle") is False


# --- The start sequence ------------------------------------------------------------------


async def test_a_start_goes_through_its_stages(socket_enabled: None) -> None:
    sequence = StartSequence(media_delay=2, buffer_delay=1)
    async with KodiSim(start_sequence=sequence) as sim, aiohttp.ClientSession() as session:
        client = RpcClient(sim, session)

        async def stage() -> tuple[bool, bool, bool, bool]:
            booleans = await client.call(
                "XBMC.GetInfoBooleans",
                booleans=["Player.HasMedia", "Player.Caching", "Player.Playing"],
            )
            players = await client.call("Player.GetActivePlayers")
            return (
                booleans["Player.HasMedia"],
                bool(players),
                booleans["Player.Caching"],
                booleans["Player.Playing"],
            )

        assert await client.call("Player.Open", item=FILM) == "OK"
        assert await stage() == (True, False, False, False)
        sim.advance(1.5)
        assert await stage() == (True, False, False, False)
        sim.advance(1)  # 2.5 s: the player is there and buffers
        assert await stage() == (True, True, True, True)
        assert (await props(client, "cachepercentage"))["cachepercentage"] < 100
        sim.advance(1)  # 3.5 s: it plays
        assert await stage() == (True, True, False, True)
        time = (await props(client, "time"))["time"]
        assert time["seconds"] == 0  # the clock started when buffering ended
        assert [n["method"] for n in sim.notifications][:1] == ["Player.OnPlay"]


async def test_a_start_is_instant_unless_asked_for(kodi_client: RpcClient) -> None:
    await kodi_client.call("Player.Open", item=FILM)

    assert len(await kodi_client.call("Player.GetActivePlayers")) == 1


async def test_a_stop_during_the_start_cancels_it(socket_enabled: None) -> None:
    async with KodiSim(start_sequence=True) as sim, aiohttp.ClientSession() as session:
        client = RpcClient(sim, session)
        await client.call("Player.Open", item=FILM)
        assert await client.call("Player.Stop", playerid=1) == "OK"
        sim.advance(60)

        assert await client.call("Player.GetActivePlayers") == []
        booleans = await client.call("XBMC.GetInfoBooleans", booleans=["Player.HasMedia"])
        assert booleans == {"Player.HasMedia": False}


async def test_opening_during_a_start_restarts_it(socket_enabled: None) -> None:
    async with KodiSim(start_sequence=StartSequence(2, 0)) as sim, aiohttp.ClientSession() as s:
        client = RpcClient(sim, s)
        await client.call("Player.Open", item=FILM)
        sim.advance(1.5)
        await client.call("Player.Open", item={"movieid": 327})
        sim.advance(1.5)
        assert await client.call("Player.GetActivePlayers") == []
        sim.advance(1)

        item = (await client.call("Player.GetItem", playerid=1, properties=["title"]))["item"]
        assert item["title"] == "The Odyssey"


# --- The end of an item ------------------------------------------------------------------


async def test_the_end_of_the_only_item_stops_the_player(
    kodi_sim: KodiSim, kodi_client: RpcClient
) -> None:
    await kodi_client.call("Player.Open", item=FILM)
    kodi_sim.advance(100000)

    assert await kodi_client.call("Player.GetActivePlayers") == []
    stops = [n for n in kodi_sim.notifications if n["method"] == "Player.OnStop"]
    assert [s["params"]["data"] for s in stops] == [
        {"end": True, "item": {"type": "movie", "id": 268}}
    ]
    window = await kodi_client.call("GUI.GetProperties", properties=["currentwindow"])
    assert window["currentwindow"]["id"] == 10000
    labels = await kodi_client.call("XBMC.GetInfoLabels", labels=["VideoPlayer.Title"])
    assert labels["VideoPlayer.Title"] == "Five Nights at Freddy's"


async def test_the_end_of_an_item_starts_the_next_one(
    kodi_sim: KodiSim, kodi_client: RpcClient
) -> None:
    await kodi_client.call("Player.Open", item=FILM)
    await kodi_client.call("Playlist.Add", playlistid=1, item={"movieid": 327})
    kodi_sim.advance(6566 + 10)  # the first film is 6566 s long

    item = (await kodi_client.call("Player.GetItem", playerid=1, properties=["title"]))["item"]
    assert item["title"] == "The Odyssey"
    assert (await props(kodi_client, "position"))["position"] == 1
    time = (await props(kodi_client, "time"))["time"]
    assert (time["minutes"], time["seconds"]) == (0, 10)  # counted from the first one's end
    methods = [n["method"] for n in kodi_sim.notifications]
    assert methods[3:5] == ["Player.OnStop", "Player.OnPlay"]
    assert kodi_sim.notifications[3]["params"]["data"]["end"] is True


async def test_repeat_modes_at_the_end(kodi_sim: KodiSim, kodi_client: RpcClient) -> None:
    await kodi_client.call("Player.Open", item=FILM)
    await kodi_client.call("Player.SetRepeat", playerid=1, repeat="one")
    kodi_sim.advance(6566 + 5)
    assert (await props(kodi_client, "position"))["position"] == 0
    assert (await props(kodi_client, "speed"))["speed"] == 1

    await kodi_client.call("Playlist.Add", playlistid=1, item={"movieid": 327})
    await kodi_client.call("Player.SetRepeat", playerid=1, repeat="all")
    kodi_sim.advance(6566 + 5)  # film 268 again, then on to the second item
    assert (await props(kodi_client, "position"))["position"] == 1
    kodi_sim.advance(10**6)  # past both items, over and over
    assert len(await kodi_client.call("Player.GetActivePlayers")) == 1


async def test_a_paused_item_does_not_end(kodi_sim: KodiSim, kodi_client: RpcClient) -> None:
    await kodi_client.call("Player.Open", item=FILM)
    await kodi_client.call("Player.PlayPause", playerid=1)
    kodi_sim.advance(100000)

    assert len(await kodi_client.call("Player.GetActivePlayers")) == 1


async def test_stopping_at_the_end_says_so(kodi_sim: KodiSim, kodi_client: RpcClient) -> None:
    await kodi_client.call("Player.Open", item=FILM)
    await kodi_client.call("Player.PlayPause", playerid=1)
    await kodi_client.call("Player.Seek", playerid=1, value={"percentage": 100})
    await kodi_client.call("Player.Stop", playerid=1)
    await kodi_client.call("Player.Open", item=FILM)
    await kodi_client.call("Player.Stop", playerid=1)

    stops = [
        n["params"]["data"]["end"] for n in kodi_sim.notifications if n["method"] == "Player.OnStop"
    ]
    assert stops == [True, False]


# --- Edits of the playing queue ----------------------------------------------------------


async def current(client: RpcClient) -> tuple[int, str]:
    position = (await props(client, "position"))["position"]
    item = (await client.call("Player.GetItem", playerid=1, properties=["title"]))["item"]
    return position, item["title"]


async def test_queue_edits_keep_the_position_on_the_playing_item(kodi_client: RpcClient) -> None:
    await kodi_client.call("Player.Open", item=FILM)
    for movie in (327, 1, 249):
        await kodi_client.call("Playlist.Add", playlistid=1, item={"movieid": movie})
    await kodi_client.call("Player.GoTo", playerid=1, to=2)  # "2001: A Space Odyssey"
    assert await current(kodi_client) == (2, "2001: A Space Odyssey")

    await kodi_client.call("Playlist.Remove", playlistid=1, position=0)
    assert (await props(kodi_client, "position"))["position"] == 1
    await kodi_client.call("Playlist.Remove", playlistid=1, position=2)  # after: no change
    assert (await props(kodi_client, "position"))["position"] == 1
    await kodi_client.call("Playlist.Insert", playlistid=1, position=0, item={"movieid": 249})
    assert (await props(kodi_client, "position"))["position"] == 2
    await kodi_client.call("Playlist.Swap", playlistid=1, position1=2, position2=0)
    assert (await props(kodi_client, "position"))["position"] == 0
    await kodi_client.call("Playlist.Swap", playlistid=1, position1=1, position2=0)
    assert (await props(kodi_client, "position"))["position"] == 1
    await kodi_client.call("Playlist.Swap", playlistid=1, position1=1, position2=2)
    assert (await props(kodi_client, "position"))["position"] == 2
    assert (await current(kodi_client))[1] == "2001: A Space Odyssey"
    queue_titles = await queue(kodi_client)
    assert queue_titles[2] == "2001: A Space Odyssey"


async def test_the_playing_item_cannot_be_removed(
    kodi_sim: KodiSim, kodi_client: RpcClient
) -> None:
    await kodi_client.call("Player.Open", item=FILM)
    await kodi_client.call("Playlist.Add", playlistid=1, item={"movieid": 327})

    refused = await kodi_client.reply("Playlist.Remove", {"playlistid": 1, "position": 0})
    removed = await kodi_client.call("Playlist.Remove", playlistid=1, position=1)

    assert refused["error"]["code"] == -32602
    assert removed == "OK"
    assert len(await queue(kodi_client)) == 1
    assert [w.params["position"] for w in kodi_sim.writes if w.method == "Playlist.Remove"] == [
        0,
        1,
    ]


async def test_clearing_the_queue_leaves_the_player_playing(
    kodi_sim: KodiSim, kodi_client: RpcClient
) -> None:
    await kodi_client.call("Player.Open", item=FILM)
    await kodi_client.call("Playlist.Add", playlistid=1, item={"movieid": 327})

    await kodi_client.call("Playlist.Clear", playlistid=1)

    assert await queue(kodi_client) == []
    assert (await current(kodi_client))[1] == "Five Nights at Freddy's"
    assert (await props(kodi_client, "speed"))["speed"] == 1
    kodi_sim.advance(100000)  # nothing follows: it ends
    assert await kodi_client.call("Player.GetActivePlayers") == []
