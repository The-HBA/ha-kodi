"""`kodi_remote/subscribe`: the live state, by push or by polling, against the simulator.

The simulator's websocket and its start sequence are partly guessed (the box was never
recorded over port 9090), so these tests check what changes, not Kodi's exact notifications.
"""

from __future__ import annotations

import asyncio

from homeassistant.helpers import device_registry as dr
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tools.kodi_sim import KodiSim

from .conftest import setup_kodi
from .helpers import ADDON, FILM, next_state, no_event, state_where, subscribe


async def test_first_event_is_the_full_idle_state(hass, hass_ws_client, kodi_entry):
    ws = await hass_ws_client(hass)
    _, state = await subscribe(ws, kodi_entry)
    assert state["available"] is True
    assert state["player"]["state"] == "idle"
    assert state["player"]["item"] is None
    assert state["window"] == {"id": 10000, "name": "home"}
    assert state["keyboard"] is None
    assert state["volume"] == {"level": 100, "muted": False}
    assert state["updated_at"]
    assert set(state) == {
        "available",
        "connection",
        "player",
        "window",
        "keyboard",
        "volume",
        "updated_at",
    }


async def test_push_connects_and_reports_a_started_film(
    hass, hass_ws_client, kodi_entry, kodi_sim, kodi_client
):
    ws = await hass_ws_client(hass)
    _, state = await subscribe(ws, kodi_entry)
    if state["connection"] != "websocket":
        state = await state_where(ws, lambda s: s["connection"] == "websocket")
    await kodi_client.call("Player.Open", item=FILM)
    state = await state_where(ws, lambda s: s["player"]["state"] == "playing")
    player = state["player"]
    assert state["connection"] == "websocket"
    assert player["player"] == {"id": 1, "type": "video"}
    assert player["item"]["kind"] == "movie"
    assert player["item"]["id"] == 268
    assert player["item"]["title"]
    assert player["speed"] == 1
    assert player["duration"] > 0
    assert player["can_seek"] is True
    assert player["audio_streams"]
    assert player["audio_streams"][0].keys() >= {"index", "language", "codec", "channels"}
    assert player["subtitles"]
    assert isinstance(player["current_audio"], int)
    assert player["queue_length"] >= 1
    assert state["window"]["name"] == "fullscreenvideo"
    tech = player["tech"]
    assert tech.keys() == {
        "resolution",
        "hdr",
        "video_codec",
        "video_decoder",
        "fps",
        "audio_codec",
        "channels",
        "passthrough",
        "screen",
    }
    assert tech["resolution"] == "4K"
    assert isinstance(tech["fps"], float)
    assert tech["passthrough"] is True  # "pt-truehd" in the recording
    assert "Full screen" not in tech["screen"]

    await kodi_client.call("Player.PlayPause", playerid=1)
    state = await state_where(ws, lambda s: s["player"]["state"] == "paused")
    assert state["player"]["speed"] == 0
    await kodi_client.call("Player.Stop", playerid=1)
    state = await state_where(ws, lambda s: s["player"]["state"] == "idle")
    assert state["player"]["item"] is None
    assert state["player"]["tech"] is None


async def test_addon_item_has_no_database_id(hass, hass_ws_client, kodi_entry, kodi_client):
    ws = await hass_ws_client(hass)
    await subscribe(ws, kodi_entry)
    await kodi_client.call("Player.Open", item=ADDON)
    state = await state_where(ws, lambda s: s["player"]["state"] == "playing")
    item = state["player"]["item"]
    assert item["id"] is None
    assert item["kind"] == "video"
    assert item["file"].startswith("plugin://plugin.video.jellyfin/")
    assert item["source"] == "plugin.video.jellyfin"
    assert item["title"] == "Family video 1"


async def test_picture_urls_in_the_state_are_signed_and_load(  # noqa: PLR0917
    hass, hass_ws_client, hass_client_no_auth, kodi_entry, kodi_sim, kodi_client
):
    ws = await hass_ws_client(hass)
    await subscribe(ws, kodi_entry)
    await kodi_client.call("Player.Open", item=ADDON)
    state = await state_where(ws, lambda s: s["player"]["state"] == "playing")
    art = state["player"]["item"]["art"]
    assert set(art) == {"poster", "fanart", "thumb", "clearlogo"}
    assert art["poster"].startswith(f"/api/kodi_remote/image/{kodi_entry.entry_id}?u=")
    assert "authSig=" in art["poster"]
    client = await hass_client_no_auth()
    response = await client.get(art["poster"])
    assert response.status == 200
    assert response.content_type == "image/png"
    assert art["fanart"] is None  # Kodi's "image://%20/" means no picture


async def test_keyboard_prompt_appears_and_clears(hass, hass_ws_client, kodi_entry, kodi_sim):
    ws = await hass_ws_client(hass)
    await subscribe(ws, kodi_entry)
    await kodi_sim.open_keyboard("Search", "keyboard")
    state = await state_where(ws, lambda s: s["keyboard"] is not None)
    assert state["keyboard"]["title"] == "Search"
    assert state["keyboard"]["type"] == "keyboard"
    await kodi_sim.dismiss_keyboard()
    state = await state_where(ws, lambda s: s["keyboard"] is None)
    assert state["available"] is True


async def test_volume_change_is_pushed(hass, hass_ws_client, kodi_entry, kodi_client):
    ws = await hass_ws_client(hass)
    await subscribe(ws, kodi_entry)
    await kodi_client.call("Application.SetVolume", volume=35)
    state = await state_where(ws, lambda s: s["volume"]["level"] == 35)
    assert state["volume"]["muted"] is False
    await kodi_client.call("Application.SetMute", mute=True)
    await state_where(ws, lambda s: s["volume"]["muted"] is True)


async def test_polling_when_the_websocket_is_off(
    hass, hass_ws_client, polling_entry, kodi_sim, kodi_client
):
    ws = await hass_ws_client(hass)
    _, state = await subscribe(ws, polling_entry)
    assert state["connection"] == "polling"
    await kodi_client.call("Player.Open", item=FILM)
    state = await state_where(ws, lambda s: s["player"]["state"] == "playing", timeout=5)
    assert state["connection"] == "polling"
    assert kodi_sim.sockets == set()  # nothing opened port 9090


async def test_polling_covers_a_missing_websocket(hass, hass_ws_client, kodi_sim, kodi_client):
    # Websocket wanted, but nothing listens on the port: the card must still work.
    entry = await setup_kodi(hass, kodi_sim, scan_interval_active=0.5)
    hass.config_entries.async_update_entry(entry, data={**entry.data, "ws_port": 1})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)
    _, state = await subscribe(ws, entry)
    assert state["connection"] == "polling"
    await kodi_client.call("Player.Open", item=FILM)
    await state_where(ws, lambda s: s["player"]["state"] == "playing", timeout=5)
    await hass.config_entries.async_unload(entry.entry_id)


async def test_subscribing_speeds_polling_up_and_leaving_slows_it_down(
    hass, hass_ws_client, polling_entry
):
    coordinator = hass.data["kodi_remote"][polling_entry.entry_id]
    assert coordinator.update_interval.total_seconds() == 10
    ws = await hass_ws_client(hass)
    message_id, _ = await subscribe(ws, polling_entry)
    assert coordinator.subscribers == 1
    assert coordinator.update_interval.total_seconds() == 0.5
    await ws.send_json_auto_id({"type": "unsubscribe_events", "subscription": message_id})
    result = await ws.receive_json()
    assert result["success"]
    assert coordinator.subscribers == 0
    assert coordinator.update_interval.total_seconds() == 10


async def test_closing_the_connection_ends_the_subscription(hass, hass_ws_client, polling_entry):
    coordinator = hass.data["kodi_remote"][polling_entry.entry_id]
    ws = await hass_ws_client(hass)
    await subscribe(ws, polling_entry)
    await ws.close()
    await hass.async_block_till_done()
    assert coordinator.subscribers == 0


async def test_something_playing_polls_fast_even_without_a_card(hass, polling_entry, kodi_client):
    coordinator = hass.data["kodi_remote"][polling_entry.entry_id]
    await kodi_client.call("Player.Open", item=FILM)
    await coordinator.async_refresh()
    assert coordinator.data.player.state == "playing"
    assert coordinator.update_interval.total_seconds() == 0.5
    await kodi_client.call("Player.Stop", playerid=1)
    await coordinator.async_refresh()
    assert coordinator.update_interval.total_seconds() == 10


async def test_the_position_is_not_sent_every_second(
    hass, hass_ws_client, polling_entry, kodi_sim, kodi_client
):
    coordinator = hass.data["kodi_remote"][polling_entry.entry_id]
    await kodi_client.call("Player.Open", item=FILM)
    await coordinator.async_refresh()
    ws = await hass_ws_client(hass)
    await subscribe(ws, polling_entry)
    kodi_sim.advance(1.0)
    await coordinator.async_refresh()
    await no_event(ws, 0.2)
    kodi_sim.advance(60.0)  # a jump the client cannot work out itself
    await coordinator.async_refresh()
    state = await next_state(ws)
    assert state["player"]["position"] > 60


async def test_buffering_is_reported_when_kodi_caches(hass, hass_ws_client, socket_enabled):
    async with KodiSim(websocket=False, start_sequence=True) as sim:
        entry = await setup_kodi(hass, sim, websocket=False)
        coordinator = hass.data["kodi_remote"][entry.entry_id]
        await coordinator.client.call("Player.Open", {"item": FILM})
        seen = set()
        for _ in range(8):
            sim.advance(0.3)
            await coordinator.async_refresh()
            seen.add(coordinator.data.player.state)
        # The recording never caught the real cache window for long (contracts, open points):
        # the simulator's start sequence is a guess, so we only require it ends up playing.
        assert "playing" in seen
        assert seen <= {"idle", "buffering", "playing"}
        await hass.config_entries.async_unload(entry.entry_id)


async def test_offline_when_kodi_goes_away(hass, socket_enabled):
    sim = KodiSim(websocket=False)
    await sim.start()
    entry = await setup_kodi(hass, sim, websocket=False)
    coordinator = hass.data["kodi_remote"][entry.entry_id]
    assert coordinator.data.available is True
    await sim.stop()
    await coordinator.async_refresh()
    state = coordinator.data
    assert state.available is False
    assert state.connection == "offline"
    assert state.player.state == "off"
    assert state.window is None
    assert state.player.item is None
    await hass.config_entries.async_unload(entry.entry_id)


async def test_push_down_is_reported(hass, hass_ws_client, kodi_entry, kodi_sim):
    ws = await hass_ws_client(hass)
    _, state = await subscribe(ws, kodi_entry)
    if state["connection"] != "websocket":
        await state_where(ws, lambda s: s["connection"] == "websocket")
    for socket in list(kodi_sim.sockets):
        await socket.close()
    state = await state_where(ws, lambda s: s["connection"] != "websocket", timeout=5)
    assert state["connection"] == "polling"
    assert state["available"] is True


async def test_unload_stops_everything(hass, kodi_entry, kodi_sim):
    coordinator = hass.data["kodi_remote"][kodi_entry.entry_id]
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(kodi_entry.entry_id)
    assert kodi_entry.entry_id not in hass.data["kodi_remote"]
    assert not coordinator.push_connected
    async with asyncio.timeout(2):  # Kodi's side of the socket closes a moment later
        while kodi_sim.sockets:  # noqa: ASYNC110
            await asyncio.sleep(0.02)


async def test_target_errors(hass, hass_ws_client, kodi_entry):
    ws = await hass_ws_client(hass)
    await ws.send_json_auto_id({"type": "kodi_remote/subscribe", "entry_id": "nope"})
    assert (await ws.receive_json())["error"]["code"] == "not_found"
    await ws.send_json_auto_id({"type": "kodi_remote/subscribe"})
    assert (await ws.receive_json())["error"]["code"] == "invalid_format"
    await ws.send_json_auto_id(
        {"type": "kodi_remote/subscribe", "entry_id": kodi_entry.entry_id, "device_id": "x"}
    )
    assert (await ws.receive_json())["error"]["code"] == "invalid_format"


async def test_device_id_names_the_box(hass, hass_ws_client, kodi_entry):
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=kodi_entry.entry_id, identifiers={("kodi_remote", "mac-1")}
    )
    ws = await hass_ws_client(hass)
    await ws.send_json_auto_id({"type": "kodi_remote/subscribe", "device_id": device.id})
    assert (await ws.receive_json())["success"]
    assert (await ws.receive_json())["event"]["state"]["available"] is True
    await ws.send_json_auto_id({"type": "kodi_remote/subscribe", "device_id": "unknown"})
    assert (await ws.receive_json())["error"]["code"] == "not_found"


@pytest.mark.parametrize("user", ["admin", "read_only"])
async def test_every_user_may_subscribe(
    hass, hass_ws_client, hass_read_only_access_token, kodi_entry, user
):
    token = hass_read_only_access_token if user == "read_only" else None
    ws = await hass_ws_client(hass, token) if token else await hass_ws_client(hass)
    _, state = await subscribe(ws, kodi_entry)
    assert state["available"] is True


async def test_a_polled_keyboard_is_kept_when_push_has_none(hass, kodi_entry, kodi_sim):
    coordinator = hass.data["kodi_remote"][kodi_entry.entry_id]
    async with asyncio.timeout(3):
        while not coordinator.push_connected:  # noqa: ASYNC110
            await asyncio.sleep(0.02)
    coordinator._push_keyboard = None
    kodi_sim.show_keyboard("Search", "keyboard", "")  # no notification flushed to Kodi's socket
    await coordinator.async_refresh()
    assert coordinator.data.keyboard is not None
    assert coordinator.data.keyboard["title"] == "Search"
    # A reconnect forgets what an earlier socket said.
    coordinator._push_keyboard = {"title": "old", "type": "keyboard", "value": ""}
    coordinator._on_push_connection(up=True)
    assert coordinator._push_keyboard is None


async def test_a_failed_setup_stops_the_coordinator(hass, kodi_sim, monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("platform failed")

    monkeypatch.setattr(hass.config_entries, "async_forward_entry_setups", boom)
    entry = MockConfigEntry(
        domain="kodi_remote",
        unique_id="mac-1",
        data={
            "host": kodi_sim.host,
            "port": kodi_sim.port,
            "username": kodi_sim.username,
            "password": kodi_sim.password,
            "ws_port": kodi_sim.ws_port,
        },
    )
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.entry_id not in hass.data["kodi_remote"]
    async with asyncio.timeout(2):
        while kodi_sim.sockets:  # noqa: ASYNC110
            await asyncio.sleep(0.02)
