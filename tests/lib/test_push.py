"""The optional websocket listener against the simulator's port 9090.

The simulator's notifications are copied from Kodi's documentation and partly guessed (the
box's websocket was never recorded), so the tests check what the listener does with them:
which it passes on, when it reports the socket up or down, and that it reconnects.
"""

from __future__ import annotations

import asyncio

import aiohttp
import pytest

from custom_components.kodi_remote.lib.push import KodiPush

FILM = {"movieid": 268}


class Listener:
    def __init__(self):
        self.messages: list[tuple[str, object]] = []
        self.connection: list[bool] = []

    def on_message(self, method, data):
        self.messages.append((method, data))

    def on_connection(self, up):
        self.connection.append(up)

    @property
    def methods(self):
        return [m for m, _ in self.messages]

    async def until(self, test, timeout=3.0):  # noqa: ASYNC109
        async with asyncio.timeout(timeout):
            while not test():  # noqa: ASYNC110
                await asyncio.sleep(0.01)


@pytest.fixture
async def session():
    async with aiohttp.ClientSession() as session:
        yield session


@pytest.fixture
def listener():
    return Listener()


def make(session, sim, listener, *, port=None, backoff=(0.05, 0.1)):
    return KodiPush(
        session,
        sim.host,
        sim.ws_port if port is None else port,
        on_message=listener.on_message,
        on_connection=listener.on_connection,
        backoff=backoff,
    )


async def test_connects_and_reports_up(session, kodi_sim, listener):
    push = make(session, kodi_sim, listener)
    assert not push.connected
    push.start()
    await listener.until(lambda: push.connected)
    assert listener.connection == [True]
    assert push.url == f"ws://127.0.0.1:{kodi_sim.ws_port}/jsonrpc"
    await push.stop()
    assert not push.connected
    assert listener.connection == [True, False]


async def test_passes_on_playback_notifications(session, kodi_sim, kodi_client, listener):
    push = make(session, kodi_sim, listener)
    push.start()
    await listener.until(lambda: push.connected)
    await kodi_client.call("Player.Open", item=FILM)
    await kodi_client.call("Player.PlayPause", playerid=1)
    await kodi_client.call("Player.Stop", playerid=1)
    await listener.until(lambda: "Player.OnStop" in listener.methods)
    assert listener.methods[:2] == ["Player.OnPlay", "Player.OnAVStart"]
    assert "Player.OnPause" in listener.methods
    play = dict(listener.messages)["Player.OnPlay"]
    assert play["player"]["playerid"] == 1
    assert play["item"] == {"type": "movie", "id": 268}
    await push.stop()


async def test_passes_on_keyboard_requests(session, kodi_sim, listener):
    push = make(session, kodi_sim, listener)
    push.start()
    await listener.until(lambda: push.connected)
    await kodi_sim.open_keyboard("Search", "keyboard", "ab")
    await kodi_sim.dismiss_keyboard()
    await listener.until(lambda: "Input.OnInputFinished" in listener.methods)
    assert listener.messages[0] == (
        "Input.OnInputRequested",
        {"title": "Search", "type": "keyboard", "value": "ab"},
    )
    assert listener.messages[-1] == ("Input.OnInputFinished", None)
    await push.stop()


async def test_passes_on_volume_and_ignores_other_notifications(
    session, kodi_sim, kodi_client, listener
):
    push = make(session, kodi_sim, listener)
    push.start()
    await listener.until(lambda: push.connected)
    kodi_sim.notify("VideoLibrary.OnScanStarted", None)
    kodi_sim.notify("Other.OnThing", {"x": 1})
    kodi_sim.notify("System.OnWake", None)
    kodi_sim.notify("GUI.OnScreensaverActivated", None)
    await kodi_sim.flush()
    await kodi_client.call("Application.SetVolume", volume=20)
    await listener.until(lambda: "Application.OnVolumeChanged" in listener.methods)
    assert listener.methods == [
        "System.OnWake",
        "GUI.OnScreensaverActivated",
        "Application.OnVolumeChanged",
    ]
    assert listener.messages[-1][1] == {"muted": False, "volume": 20}
    await push.stop()


async def test_bad_messages_do_not_stop_the_listener(session, kodi_sim, listener):
    push = make(session, kodi_sim, listener)
    push.start()
    await listener.until(lambda: push.connected)
    for socket in list(kodi_sim.sockets):
        await socket.send_str("{not json")
        await socket.send_str("[1, {}, null]")
        await socket.send_json({"method": 5})
        await socket.send_json({"method": "Player.OnPlay"})  # no params: data is None
    await listener.until(lambda: listener.messages)
    assert listener.messages == [("Player.OnPlay", None)]
    assert push.connected
    await push.stop()


async def test_a_failing_callback_does_not_stop_the_listener(session, kodi_sim, listener):
    calls = []

    def boom(method, data):
        calls.append(method)
        raise RuntimeError("callback bug")

    push = KodiPush(
        session,
        kodi_sim.host,
        kodi_sim.ws_port,
        on_message=boom,
        on_connection=listener.on_connection,
    )
    push.start()
    await listener.until(lambda: push.connected)
    kodi_sim.notify("System.OnWake", None)
    kodi_sim.notify("System.OnSleep", None)
    await kodi_sim.flush()
    await listener.until(lambda: len(calls) == 2)
    assert push.connected
    await push.stop()


async def test_reconnects_after_the_socket_drops(session, kodi_sim, listener):
    push = make(session, kodi_sim, listener)
    push.start()
    await listener.until(lambda: push.connected)
    for socket in list(kodi_sim.sockets):
        await socket.close()
    await listener.until(lambda: listener.connection == [True, False, True])
    assert push.connected
    await push.stop()
    assert listener.connection == [True, False, True, False]


async def test_unreachable_websocket_retries_and_stays_quiet(session, kodi_sim, listener):
    push = make(session, kodi_sim, listener, port=1, backoff=(0.02, 0.02))
    push.start()
    await listener.until(lambda: push.attempts >= 3)
    assert not push.connected
    assert listener.connection == []  # never up, so never "down"
    await push.stop()
    assert listener.connection == []


async def test_backoff_grows_then_holds(session, kodi_sim, listener, monkeypatch):
    waits: list[float] = []
    real_sleep = asyncio.sleep

    async def sleep(delay):
        if delay >= 1:  # the listener's waits; the test's own polling is shorter
            waits.append(delay)
        await real_sleep(0.001)

    monkeypatch.setattr("custom_components.kodi_remote.lib.push.asyncio.sleep", sleep)
    push = make(session, kodi_sim, listener, port=1, backoff=(1, 2, 5))
    push.start()
    await listener.until(lambda: len(waits) >= 5)
    await push.stop()
    assert waits[:5] == [1, 2, 5, 5, 5]  # grows, then stays at the last value


async def test_connects_late_when_kodi_starts_later(session, kodi_sim, listener):
    # Port is wrong at first; the listener keeps trying (here: pointed at the right one).
    push = make(session, kodi_sim, listener, port=1, backoff=(0.02,))
    push.start()
    await listener.until(lambda: push.attempts >= 2)
    push.port = kodi_sim.ws_port
    await listener.until(lambda: push.connected)
    assert listener.connection == [True]
    await push.stop()


async def test_start_twice_and_stop_twice_are_harmless(session, kodi_sim, listener):
    push = make(session, kodi_sim, listener)
    push.start()
    push.start()
    await listener.until(lambda: push.connected)
    assert len(kodi_sim.sockets) == 1
    await push.stop()
    await push.stop()
