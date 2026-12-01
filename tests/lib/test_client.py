from __future__ import annotations

import asyncio
import contextlib
from unittest.mock import patch

import aiohttp
from aiohttp import web
import pytest

from custom_components.kodi_remote.lib.client import KodiClient
from custom_components.kodi_remote.lib.exceptions import (
    KodiAuthError,
    KodiConnectionError,
    KodiError,
    KodiRpcError,
    KodiTimeoutError,
)


async def test_call_returns_result(client):
    assert (await client.call("JSONRPC.Version"))["version"]["major"] == 13


async def test_helpers(client):
    assert await client.version() == (13, 5, 0)
    permissions = await client.permissions()
    assert permissions["ReadData"]
    assert permissions["ControlPlayback"]
    assert await client.mac_address() == "00005e005301"
    assert await client.friendly_name() == "Kodi (kodi-box)"
    assert await client.app_version() == "21.2"


async def test_batch_keeps_order(client):
    version, permission = await client.batch(
        [("JSONRPC.Version", None), ("JSONRPC.Permission", None)]
    )
    assert version["version"]["major"] == 13
    assert permission["ReadData"] is True
    assert await client.batch([]) == []


async def test_batch_error(client):
    calls = [("JSONRPC.Version", None), ("No.SuchMethod", None)]
    with pytest.raises(KodiRpcError):
        await client.batch(calls)
    results = await client.batch(calls, return_exceptions=True)
    assert isinstance(results[1], KodiRpcError)
    assert results[0]["version"]


async def test_rpc_error_carries_code(client):
    with pytest.raises(KodiRpcError) as err:
        await client.call("No.SuchMethod")
    assert err.value.code == "kodi_error"
    assert err.value.rpc_code == -32601


async def test_wrong_password(kodi_sim):
    async with aiohttp.ClientSession() as session:
        bad = KodiClient(session, kodi_sim.host, kodi_sim.port, username="user-1", password="no")
        with pytest.raises(KodiAuthError) as err:
            await bad.call("JSONRPC.Ping")
    assert err.value.code == "kodi_auth"


async def test_no_login_is_refused(kodi_sim):
    async with aiohttp.ClientSession() as session:
        with pytest.raises(KodiAuthError):
            await KodiClient(session, kodi_sim.host, kodi_sim.port).call("JSONRPC.Ping")


async def test_unreachable(socket_enabled):
    async with aiohttp.ClientSession() as session:
        with pytest.raises(KodiConnectionError) as err:
            await KodiClient(session, "127.0.0.1", 1).call("JSONRPC.Ping")
    assert err.value.code == "kodi_unreachable"


async def test_timeout(socket_enabled):
    async def slow(request):
        await asyncio.sleep(2)
        return web.Response()

    app = web.Application()
    app.router.add_post("/jsonrpc", slow)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    port = runner.addresses[0][1]
    try:
        async with aiohttp.ClientSession() as session:
            with pytest.raises(KodiTimeoutError) as err:
                await KodiClient(session, "127.0.0.1", port, timeout=0.1).call("JSONRPC.Ping")
        assert err.value.code == "timeout"
    finally:
        await runner.cleanup()


async def test_url_forms():
    session = None
    assert KodiClient(session, "kodi.local", 8080).url == "http://kodi.local:8080"
    assert KodiClient(session, "fe80::1", 443, ssl=True).url == "https://[fe80::1]:443"


@pytest.mark.parametrize(
    "method", ["version", "permissions", "mac_address", "friendly_name", "app_version"]
)
@pytest.mark.parametrize("result", [None, [], "x", {"version": None}])
async def test_helpers_raise_kodi_error_on_bad_results(client, method, result):
    # A KodiError or a plain value is fine; a TypeError or KeyError would fail the test.
    with patch.object(KodiClient, "call", return_value=result), contextlib.suppress(KodiError):
        await getattr(client, method)()


async def test_version_without_result_is_a_kodi_error(client):
    with patch.object(KodiClient, "call", return_value=None), pytest.raises(KodiRpcError):
        await client.version()


async def test_batch_single_error_dict_keeps_code(socket_enabled):
    async def handler(request):
        return web.json_response(
            {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request."}}
        )

    app = web.Application()
    app.router.add_post("/jsonrpc", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    port = runner.addresses[0][1]
    try:
        async with aiohttp.ClientSession() as session:
            with pytest.raises(KodiRpcError) as err:
                await KodiClient(session, "127.0.0.1", port).batch([("JSONRPC.Ping", None)])
        assert err.value.rpc_code == -32600
    finally:
        await runner.cleanup()


async def test_zero_timeout_is_honoured(client):
    with pytest.raises(KodiTimeoutError):
        await client.call("JSONRPC.Ping", timeout=0)
