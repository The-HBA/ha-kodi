"""Login, JSON-RPC envelopes, errors, batches and the image route."""

from __future__ import annotations

import aiohttp
import pytest

from tools.kodi_sim import KodiSim, RpcClient
from tools.kodi_sim.client import KodiRpcError

PING = {"jsonrpc": "2.0", "id": 1, "method": "JSONRPC.Ping"}


async def test_the_login_is_checked(kodi_sim: KodiSim, kodi_client: RpcClient) -> None:
    wrong = {"Authorization": "Basic dXNlcjpwYXNz"}
    for headers in ({}, wrong, {"Authorization": "Bearer abc"}, {"Authorization": "Basic !!"}):
        async with await kodi_client.raw(PING, headers=headers) as response:
            assert response.status == 401
            assert "Basic" in response.headers["WWW-Authenticate"]
    async with await kodi_client.raw(PING) as response:
        assert response.status == 200
        assert await response.json() == {"jsonrpc": "2.0", "id": 1, "result": "pong"}


async def test_a_wrong_login_does_not_reach_the_box(
    kodi_sim: KodiSim, kodi_client: RpcClient
) -> None:
    open_call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "Player.Open",
        "params": {"item": {"movieid": 1}},
    }
    async with await kodi_client.raw(open_call, headers={}) as response:
        assert response.status == 401
    assert kodi_sim.writes == []
    assert kodi_sim.player is None


async def test_get_requests_and_other_verbs(kodi_sim: KodiSim, kodi_client: RpcClient) -> None:
    url = f"{kodi_sim.url}/jsonrpc"
    request = '{"jsonrpc":"2.0","id":7,"method":"JSONRPC.Ping"}'
    async with kodi_client.session.get(
        url, params={"request": request}, headers=kodi_sim.auth_header
    ) as r:
        assert (await r.json())["result"] == "pong"
    async with kodi_client.session.put(url, headers=kodi_sim.auth_header) as response:
        assert response.status == 405


async def test_positional_parameters(kodi_client: RpcClient) -> None:
    answer = await kodi_client.reply("Application.SetVolume", None)
    assert answer["error"]["code"] == -32602
    async with await kodi_client.raw(
        {"jsonrpc": "2.0", "id": 1, "method": "Application.SetVolume", "params": [40]}
    ) as response:
        assert (await response.json())["result"] == 40


async def test_unknown_methods_and_bad_parameters(kodi_client: RpcClient) -> None:
    unknown = await kodi_client.reply("Nope.Nothing")
    assert unknown["error"] == {"code": -32601, "message": "Method not found."}

    # The survey found that GetAudioDelay takes no playerid.
    too_many = await kodi_client.reply("Player.GetAudioDelay", {"playerid": 1})
    assert too_many["error"]["code"] == -32602
    assert too_many["error"]["message"] == "Invalid params."
    assert too_many["error"]["data"]["stack"]["message"] == "Too many parameters"

    for method, params in (
        ("Player.Seek", {"playerid": 1}),
        ("Application.SetVolume", {"volume": 101}),
        ("Player.SetSubtitle", {"playerid": 1, "subtitle": True}),
        (
            "VideoLibrary.GetMovies",
            {"filter": {"field": "name", "operator": "contains", "value": "a"}},
        ),
        (
            "AudioLibrary.GetAlbums",
            {"filter": {"field": "title", "operator": "contains", "value": "a"}},
        ),
    ):
        answer = await kodi_client.reply(method, params)
        assert answer["error"]["code"] == -32602, (method, params)


async def test_batches_and_notifications(kodi_client: RpcClient) -> None:
    batch = [
        PING,
        {"jsonrpc": "2.0", "method": "JSONRPC.Ping"},  # no id: no answer
        {"jsonrpc": "2.0", "id": "b", "method": "Nope.Nothing"},
        {"jsonrpc": "2.0", "id": 3, "method": "Application.SetVolume", "params": {"volume": 30}},
    ]
    async with await kodi_client.raw(batch) as response:
        answers = await response.json()
    assert [a["id"] for a in answers] == [1, "b", 3]
    assert answers[0]["result"] == "pong"
    assert answers[1]["error"]["code"] == -32601
    assert answers[2]["result"] == 30

    async with await kodi_client.raw([{**PING, "id": None} | {"jsonrpc": "2.0"}]) as response:
        assert response.status == 200
    async with await kodi_client.raw([]) as response:
        assert (await response.json())["error"]["code"] == -32600
    async with await kodi_client.raw({"jsonrpc": "2.0", "method": "JSONRPC.Ping"}) as response:
        assert await response.read() == b""


async def test_broken_requests(kodi_sim: KodiSim, kodi_client: RpcClient) -> None:
    async with kodi_client.session.post(
        f"{kodi_sim.url}/jsonrpc", data="{nope", headers=kodi_sim.auth_header
    ) as response:
        assert (await response.json())["error"]["code"] == -32700
    async with await kodi_client.raw({"jsonrpc": "2.0", "id": 1}) as response:
        assert (await response.json())["error"]["code"] == -32600
    async with await kodi_client.raw(5) as response:
        assert (await response.json())["error"]["code"] == -32600


async def test_the_client_raises_for_errors(kodi_client: RpcClient) -> None:
    with pytest.raises(KodiRpcError) as caught:
        await kodi_client.call("Nope.Nothing")
    assert caught.value.code == -32601


async def test_images_need_the_login_and_are_recorded(
    kodi_sim: KodiSim, kodi_client: RpcClient
) -> None:
    encoded = "image%3A%2F%2Fhttp%253a%252f%252f192.0.2.10%253a8000%252fItems%252fitem-0001%252f"
    url = f"{kodi_sim.url}/image/{encoded}"
    async with kodi_client.session.get(url) as response:
        assert response.status == 401
    assert kodi_sim.image_requests == []
    async with kodi_client.session.get(url, headers=kodi_sim.auth_header) as response:
        assert response.status == 200
        assert response.content_type == "application/octet-stream"
        body = await response.read()
    assert body.startswith(b"\x89PNG\r\n\x1a\n")
    assert kodi_sim.image_requests == [
        "image://http%3a%2f%2f192.0.2.10%3a8000%2fItems%2fitem-0001%2f"
    ]


async def test_the_port_is_chosen_by_the_system(socket_enabled: None) -> None:
    async with KodiSim() as first, KodiSim() as second:
        assert first.port > 0
        assert first.port != second.port
        assert first.ws_port == 0
        async with aiohttp.ClientSession() as session:
            with pytest.raises(aiohttp.ClientError):
                await session.get(
                    f"http://127.0.0.1:{first.port + 1}/jsonrpc",
                    timeout=aiohttp.ClientTimeout(total=1),
                )
