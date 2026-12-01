"""The websocket: notifications, requests over it, and the on-screen keyboard."""

from __future__ import annotations

import aiohttp
import pytest

from tools.kodi_sim import KodiSim, RpcClient

FILM = {"movieid": 268}


@pytest.fixture
async def socket(kodi_sim: KodiSim, kodi_client: RpcClient) -> aiohttp.ClientWebSocketResponse:
    async with kodi_client.session.ws_connect(kodi_sim.ws_url) as ws:
        yield ws


async def received(ws: aiohttp.ClientWebSocketResponse, count: int) -> list[dict]:
    return [await ws.receive_json(timeout=2) for _ in range(count)]


async def test_the_websocket_is_off_unless_asked_for(socket_enabled: None) -> None:
    async with KodiSim() as sim:
        assert sim.websocket is False
        assert sim.ws_port == 0


async def test_requests_work_over_the_websocket(
    socket: aiohttp.ClientWebSocketResponse,
) -> None:
    await socket.send_json({"jsonrpc": "2.0", "id": 4, "method": "JSONRPC.Ping"})
    assert await socket.receive_json(timeout=2) == {"jsonrpc": "2.0", "id": 4, "result": "pong"}

    await socket.send_json([{"jsonrpc": "2.0", "id": 5, "method": "Nope.Nothing"}])
    answer = await socket.receive_json(timeout=2)
    assert answer[0]["error"]["code"] == -32601

    await socket.send_str("{bad")
    assert (await socket.receive_json(timeout=2))["error"]["code"] == -32700


async def test_play_pause_stop_and_stream_changes_are_sent(
    kodi_client: RpcClient, socket: aiohttp.ClientWebSocketResponse
) -> None:
    await kodi_client.call("Player.Open", item=FILM)
    start = await received(socket, 3)
    await kodi_client.call("Player.PlayPause", playerid=1)
    await kodi_client.call("Player.PlayPause", playerid=1)
    await kodi_client.call("Player.SetAudioStream", playerid=1, stream=1)
    await kodi_client.call("Player.SetSubtitle", playerid=1, subtitle="on")
    await kodi_client.call("Player.Stop", playerid=1)
    later = await received(socket, 5)

    assert [m["method"] for m in start] == [
        "Player.OnPlay",
        "Player.OnAVStart",
        "Player.OnAVChange",
    ]
    assert [m["method"] for m in later] == [
        "Player.OnPause",
        "Player.OnResume",
        "Player.OnAVChange",
        "Player.OnAVChange",
        "Player.OnStop",
    ]
    play = start[0]["params"]
    assert play["sender"] == "xbmc"
    assert play["data"] == {
        "item": {"type": "movie", "id": 268},
        "player": {"playerid": 1, "speed": 1},
    }
    assert later[0]["params"]["data"]["player"]["speed"] == 0
    assert later[4]["params"]["data"] == {"end": False, "item": {"type": "movie", "id": 268}}


async def test_seek_and_an_addon_item_are_sent(
    kodi_client: RpcClient, socket: aiohttp.ClientWebSocketResponse
) -> None:
    file = "plugin://plugin.video.jellyfin/?id=item-0628&mode=play&server=None"
    await kodi_client.call("Player.Open", item={"file": file})
    play = (await received(socket, 3))[0]
    await kodi_client.call("Player.Seek", playerid=1, value={"seconds": 5})
    seek = await socket.receive_json(timeout=2)

    assert play["params"]["data"]["item"] == {"type": "unknown", "title": "Family video 1"}
    assert seek["method"] == "Player.OnSeek"


async def test_volume_changes_are_sent(
    kodi_client: RpcClient, socket: aiohttp.ClientWebSocketResponse
) -> None:
    await kodi_client.call("Application.SetVolume", volume=44)
    await kodi_client.call("Application.SetMute", mute=True)

    first, second = await received(socket, 2)

    assert first["method"] == "Application.OnVolumeChanged"
    assert first["params"]["data"] == {"muted": False, "volume": 44}
    assert second["params"]["data"] == {"muted": True, "volume": 44}


async def test_notifications_are_kept_for_tests_even_without_a_socket(
    kodi_sim: KodiSim, kodi_client: RpcClient
) -> None:
    await kodi_client.call("Application.SetVolume", volume=10)

    assert [n["method"] for n in kodi_sim.notifications] == ["Application.OnVolumeChanged"]


async def test_every_client_gets_every_notification(
    kodi_sim: KodiSim, kodi_client: RpcClient
) -> None:
    async with (
        kodi_client.session.ws_connect(kodi_sim.ws_url) as one,
        kodi_client.session.ws_connect(kodi_sim.ws_url) as two,
    ):
        await kodi_client.call("Application.SetVolume", volume=12)
        assert (await one.receive_json(timeout=2))["method"] == "Application.OnVolumeChanged"
        assert (await two.receive_json(timeout=2))["method"] == "Application.OnVolumeChanged"


# --- The on-screen keyboard --------------------------------------------------------------


async def test_a_keyboard_prompt_is_announced_and_visible(
    kodi_sim: KodiSim, kodi_client: RpcClient, socket: aiohttp.ClientWebSocketResponse
) -> None:
    await kodi_sim.open_keyboard("Search", "keyboard", "")

    message = await socket.receive_json(timeout=2)
    assert message["method"] == "Input.OnInputRequested"
    assert message["params"]["data"] == {"title": "Search", "type": "keyboard", "value": ""}
    window = await kodi_client.call("GUI.GetProperties", properties=["currentwindow"])
    assert window["currentwindow"] == {"id": 10103, "label": "Virtual keyboard"}
    labels = await kodi_client.call(
        "XBMC.GetInfoLabels", labels=["Control.GetLabel(311)", "Control.GetLabel(312)"]
    )
    assert labels == {"Control.GetLabel(311)": "Search", "Control.GetLabel(312)": ""}
    booleans = await kodi_client.call(
        "XBMC.GetInfoBooleans",
        booleans=["Window.IsActive(virtualkeyboard)", "Window.IsVisible(10103)"],
    )
    assert booleans == {"Window.IsActive(virtualkeyboard)": True, "Window.IsVisible(10103)": True}


async def test_send_text_closes_the_keyboard(
    kodi_sim: KodiSim, kodi_client: RpcClient, socket: aiohttp.ClientWebSocketResponse
) -> None:
    await kodi_sim.open_keyboard("Search")
    await socket.receive_json(timeout=2)

    await kodi_client.call("Input.SendText", text="odyssey", done=True)

    finished = await socket.receive_json(timeout=2)
    assert finished["method"] == "Input.OnInputFinished"
    assert kodi_sim.keyboard is None
    assert kodi_sim.typed == ["odyssey"]
    assert kodi_sim.writes_of("Input.SendText") == [{"text": "odyssey", "done": True}]
    window = await kodi_client.call("GUI.GetProperties", properties=["currentwindow"])
    assert window["currentwindow"]["id"] == 10000
    labels = await kodi_client.call("XBMC.GetInfoLabels", labels=["Control.GetLabel(311)"])
    assert labels == {"Control.GetLabel(311)": ""}


async def test_text_without_done_stays_in_the_box(
    kodi_sim: KodiSim, kodi_client: RpcClient
) -> None:
    await kodi_sim.open_keyboard("Search", "keyboard", "ab")
    await kodi_client.call("Input.SendText", text="abc", done=False)

    assert kodi_sim.keyboard is not None
    assert kodi_sim.keyboard.value == "abc"
    labels = await kodi_client.call("XBMC.GetInfoLabels", labels=["Control.GetLabel(312)"])
    assert labels == {"Control.GetLabel(312)": "abc"}
    assert kodi_sim.typed == []


async def test_back_cancels_the_keyboard_and_a_keyboard_over_a_film_returns_to_it(
    kodi_sim: KodiSim, kodi_client: RpcClient, socket: aiohttp.ClientWebSocketResponse
) -> None:
    await kodi_client.call("Player.Open", item=FILM)
    await received(socket, 3)
    await kodi_sim.open_keyboard("Name", "keyboard")
    await socket.receive_json(timeout=2)

    await kodi_client.call("Input.Back")

    assert (await socket.receive_json(timeout=2))["method"] == "Input.OnInputFinished"
    window = await kodi_client.call("GUI.GetProperties", properties=["currentwindow"])
    assert window["currentwindow"]["id"] == 12005
    assert kodi_sim.typed == []
    await kodi_sim.dismiss_keyboard()  # nothing open: nothing happens
    assert [n["method"] for n in kodi_sim.notifications].count("Input.OnInputFinished") == 1
