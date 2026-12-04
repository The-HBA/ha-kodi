# ruff: noqa: PLR0917
"""The media player: states, attributes, transport, play, browse and search on the simulator.

The simulator keeps the player, volume and queue; real Kodi's reaction to `Player.SetSpeed`,
`SetShuffle` and `SetRepeat` while idle is a guess, so those tests check the calls and the
state the simulator reports back.
"""

from __future__ import annotations

from homeassistant.components.media_player import (
    ATTR_MEDIA_ENQUEUE,
    MediaPlayerEntityFeature as F,
)
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import setup_kodi
from .helpers import ADDON, entity_id, plain_user, settle

MP = "media_player"


@pytest.fixture
def eid(hass, kodi_entry):
    return entity_id(hass, kodi_entry, MP, "player")


async def service(hass, name, eid, domain=MP, context=None, **data):
    return await hass.services.async_call(
        domain, name, {ATTR_ENTITY_ID: eid, **data}, blocking=True, context=context
    )


async def play_film(hass, eid, kodi_sim, movie="268"):
    await service(hass, "play_media", eid, media_content_type="movie", media_content_id=movie)
    await settle(lambda: hass.states.get(eid).state == "playing")
    return kodi_sim.player


async def test_the_device_and_the_ids(hass, kodi_entry, eid):
    assert eid == "media_player.test_kodi"
    entity = er.async_get(hass).async_get(eid)
    assert entity.unique_id == kodi_entry.unique_id  # as the built-in integration
    assert entity.translation_key == "player"
    device = dr.async_get(hass).async_get(entity.device_id)
    assert device.identifiers == {("kodi_remote", kodi_entry.unique_id)}
    assert device.manufacturer == "Kodi"
    assert device.sw_version  # `Application.GetProperties version`, from the recording
    assert device.configuration_url is None
    remote = er.async_get(hass).async_get(entity_id(hass, kodi_entry, "remote", "remote"))
    assert remote.device_id == entity.device_id


async def test_features(hass, eid):
    features = hass.states.get(eid).attributes["supported_features"]
    for feature in (
        F.TURN_ON, F.TURN_OFF, F.PLAY, F.PAUSE, F.STOP, F.PREVIOUS_TRACK, F.NEXT_TRACK, F.SEEK,
        F.VOLUME_SET, F.VOLUME_STEP, F.VOLUME_MUTE, F.SHUFFLE_SET, F.REPEAT_SET, F.PLAY_MEDIA,
        F.BROWSE_MEDIA, F.SEARCH_MEDIA, F.MEDIA_ENQUEUE, F.CLEAR_PLAYLIST,
    ):  # fmt: skip
        assert features & feature, feature


async def test_idle_then_playing_with_the_attributes(hass, eid, kodi_sim):
    state = hass.states.get(eid)
    assert state.state == "idle"
    assert state.attributes["app_name"] == "Kodi"
    assert state.attributes["volume_level"] == kodi_sim.volume / 100
    assert "media_title" not in state.attributes
    await play_film(hass, eid, kodi_sim)
    attrs = hass.states.get(eid).attributes
    assert attrs["media_content_type"] == "movie"
    assert attrs["media_content_id"] == "268"
    assert attrs["media_title"]
    assert attrs["media_duration"] > 0
    assert attrs["media_position"] >= 0
    assert attrs["media_position_updated_at"] is not None
    assert attrs["shuffle"] is False
    assert attrs["repeat"] == "off"
    assert attrs["is_volume_muted"] is False


async def test_an_episode_is_content_type_tvshow(hass, eid, kodi_sim):
    episode = kodi_sim.store.results("VideoLibrary.GetEpisodes", "idle")[0]["episodes"][0]
    await service(
        hass, "play_media", eid, media_content_type="episode",
        media_content_id=str(episode["episodeid"]),
    )  # fmt: skip
    await settle(lambda: hass.states.get(eid).state == "playing")
    assert hass.states.get(eid).attributes["media_content_type"] == "tvshow"


def crafted(kind, player_type="video", state="playing", **fields):
    """A state as the coordinator would publish it (the simulator's items lack some fields)."""
    from custom_components.kodi_remote.lib.models import KodiState, MediaItem, PlayerState  # noqa: PLC0415

    return KodiState(
        available=True,
        player=PlayerState(
            state=state,
            player={"id": 1, "type": player_type},
            item=MediaItem(kind=kind, title="T", **fields),
            position=12.5,
            duration=100.0,
            updated_at="2026-12-01T21:04:05+03:00",
            repeat="one",
            shuffle=True,
        ),
        volume={"level": 40, "muted": True},
        updated_at="2026-12-01T21:04:05+03:00",
    )


async def test_the_attribute_mapping_for_every_kind(hass, kodi_entry, eid):
    coordinator = hass.data["kodi_remote"][kodi_entry.entry_id]
    cases = [
        (crafted("episode", id=5, show="Show", season=2, episode=3), "tvshow"),
        (crafted("song", "audio", id=6, artist="A", album="B"), "music"),
        (crafted("musicvideo", id=7, artist="A"), "video"),
        (crafted("video", file="plugin://x/?id=1"), "video"),
        (crafted("audio", "audio", file="plugin://x/?id=1"), "music"),
        (crafted("picture", "picture", file="smb://h/p.jpg"), "image"),
    ]
    for state, content_type in cases:
        coordinator.async_set_updated_data(state)
        await hass.async_block_till_done()
        attrs = hass.states.get(eid).attributes
        assert attrs["media_content_type"] == content_type
        assert attrs["media_position"] == 12
        assert attrs["media_duration"] == 100
        assert attrs["repeat"] == "one"
        assert attrs["shuffle"] is True
        assert attrs["volume_level"] == 0.4
        assert attrs["is_volume_muted"] is True
        # a file may hold an address or a login: it is never an attribute
        assert "plugin://" not in str(attrs)
        assert "smb://" not in str(attrs)
    coordinator.async_set_updated_data(cases[0][0])
    await hass.async_block_till_done()
    attrs = hass.states.get(eid).attributes
    assert (attrs["media_series_title"], attrs["media_season"], attrs["media_episode"]) == (
        "Show", "2", "3",
    )  # fmt: skip
    assert attrs["media_content_id"] == "5"
    coordinator.async_set_updated_data(cases[1][0])
    await hass.async_block_till_done()
    attrs = hass.states.get(eid).attributes
    assert (attrs["media_artist"], attrs["media_album_name"]) == ("A", "B")
    buffering = crafted("movie", id=1, state="buffering")
    coordinator.async_set_updated_data(buffering)
    await hass.async_block_till_done()
    assert hass.states.get(eid).state == "buffering"


async def test_pause_and_play_are_idempotent_speed_calls(hass, eid, kodi_sim):
    await play_film(hass, eid, kodi_sim)
    await service(hass, "media_pause", eid)
    await settle(lambda: hass.states.get(eid).state == "paused")
    await service(hass, "media_pause", eid)  # twice: still paused, not toggled back
    assert kodi_sim.player.speed == 0
    await service(hass, "media_play", eid)
    await settle(lambda: hass.states.get(eid).state == "playing")
    await service(hass, "media_play", eid)
    assert kodi_sim.player.speed == 1
    assert [w["speed"] for w in kodi_sim.writes_of("Player.SetSpeed")] == [0, 0, 1, 1]


async def test_transport_without_a_player_says_no_player(hass, eid, kodi_sim):
    for name in ("media_stop", "media_pause", "media_next_track", "media_previous_track"):
        with pytest.raises(ServiceValidationError) as raised:
            await service(hass, name, eid)
        assert raised.value.translation_key == "no_player"
    with pytest.raises(ServiceValidationError):
        await service(hass, "media_seek", eid, seek_position=5)
    assert kodi_sim.writes == []


async def test_stop_seek_next_previous(hass, eid, kodi_sim):
    await play_film(hass, eid, kodi_sim)
    await service(hass, "media_seek", eid, seek_position=90)
    seek = kodi_sim.writes_of("Player.Seek")[-1]["value"]
    assert seek["time"] == {"hours": 0, "minutes": 1, "seconds": 30, "milliseconds": 0}
    await service(hass, "media_next_track", eid)
    await service(hass, "media_previous_track", eid)
    assert [w["to"] for w in kodi_sim.writes_of("Player.GoTo")] == ["next", "previous"]
    await service(hass, "media_stop", eid)
    await settle(lambda: hass.states.get(eid).state == "idle")


async def test_volume_set_step_and_mute_change_kodi(hass, eid, kodi_sim):
    await service(hass, "volume_set", eid, volume_level=0.37)
    assert kodi_sim.volume == 37
    await settle(lambda: hass.states.get(eid).attributes["volume_level"] == 0.37)
    await service(hass, "volume_up", eid)
    assert kodi_sim.volume == 38
    await service(hass, "volume_down", eid)
    await service(hass, "volume_down", eid)
    assert kodi_sim.volume == 36
    await service(hass, "volume_mute", eid, is_volume_muted=True)
    await settle(lambda: hass.states.get(eid).attributes["is_volume_muted"] is True)
    await service(hass, "volume_mute", eid, is_volume_muted=False)
    assert kodi_sim.muted is False


async def test_shuffle_and_repeat(hass, eid, kodi_sim):
    await play_film(hass, eid, kodi_sim)
    await service(hass, "shuffle_set", eid, shuffle=True)
    await service(hass, "repeat_set", eid, repeat="all")
    assert kodi_sim.writes_of("Player.SetShuffle")[-1]["shuffle"] is True
    assert kodi_sim.writes_of("Player.SetRepeat")[-1]["repeat"] == "all"
    await settle(lambda: hass.states.get(eid).attributes.get("shuffle") is True)
    await settle(lambda: hass.states.get(eid).attributes.get("repeat") == "all")
    await service(hass, "repeat_set", eid, repeat="one")
    assert kodi_sim.writes_of("Player.SetRepeat")[-1]["repeat"] == "one"


@pytest.mark.parametrize(
    ("kind", "ident", "key", "value"),
    [
        ("movie", "268", "movieid", 268),
        ("song", "SONG", "songid", None),
        ("track", "SONG", "songid", None),
    ],
)
async def test_play_media_by_database_id(hass, eid, kodi_sim, kind, ident, key, value):
    if ident == "SONG":
        value = kodi_sim.store.results("AudioLibrary.GetSongs")[0]["songs"][0]["songid"]
        ident = str(value)
    await service(hass, "play_media", eid, media_content_type=kind, media_content_id=ident)
    assert kodi_sim.writes_of("Player.Open")[-1] == {"item": {key: value}}


@pytest.mark.parametrize("kind", ["file", "url", "video", "music"])
async def test_play_media_by_file_or_url(hass, eid, kodi_sim, kind):
    await service(hass, "play_media", eid, media_content_type=kind, media_content_id=ADDON["file"])
    assert kodi_sim.writes_of("Player.Open")[-1] == {"item": ADDON}


async def test_play_media_a_directory(hass, eid, kodi_sim):
    folder = "plugin://plugin.video.jellyfin/?id=item-0699&mode=browse&type=homevideos"
    # The simulator cannot open a folder (guess: real Kodi plays it), so only the call is checked.
    with pytest.raises(HomeAssistantError):
        await service(
            hass, "play_media", eid, media_content_type="directory", media_content_id=folder
        )
    assert {"item": {"directory": folder}} in [
        c.params for c in kodi_sim.calls if c.method == "Player.Open"
    ]


@pytest.mark.parametrize(
    ("kind", "ident"),
    [
        ("movie", "abc"),
        ("movie", "12\n"),
        ("movie", "-1"),
        ("movie", "99999999999"),
        ("channel", "1"),
        ("playlist", "1"),
        ("nonsense", "x"),
        ("file", ""),
    ],
)
async def test_play_media_refuses_what_it_cannot_read(hass, eid, kodi_sim, kind, ident):
    with pytest.raises(ServiceValidationError) as raised:
        await service(hass, "play_media", eid, media_content_type=kind, media_content_id=ident)
    assert raised.value.translation_key == "invalid_format"
    assert kodi_sim.writes == []


async def test_enqueue_modes(hass, eid, kodi_sim):
    await play_film(hass, eid, kodi_sim)
    for mode in ("add", "next", "play", "replace"):
        await service(
            hass, "play_media", eid, media_content_type="movie", media_content_id="173",
            **{ATTR_MEDIA_ENQUEUE: mode},
        )  # fmt: skip
    assert len(kodi_sim.writes_of("Playlist.Add")) == 1  # add -> end of the queue
    assert len(kodi_sim.writes_of("Playlist.Insert")) == 1  # next -> after the playing item
    assert len(kodi_sim.writes_of("Player.Open")) == 3  # the first film, play and replace


async def test_clear_playlist(hass, eid, kodi_sim):
    await play_film(hass, eid, kodi_sim)
    await service(hass, "play_media", eid, media_content_type="movie", media_content_id="173",
                  **{ATTR_MEDIA_ENQUEUE: "add"})  # fmt: skip
    assert len(kodi_sim.playlists[1]) == 2
    await service(hass, "clear_playlist", eid)
    assert kodi_sim.playlists[1] == []


# --- who may play what -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "ident"),
    [
        ("file", "/storage/videos/film.mkv"),
        ("directory", "special://home/"),
        ("directory", "/storage/"),
        ("video", "file:///storage/x.mkv"),
        ("file", "zip://%2fstorage%2ffilm.zip/"),
    ],
)
async def test_a_plain_user_cannot_play_the_file_system(hass, eid, kodi_sim, kind, ident):
    user = await plain_user(hass)
    with pytest.raises(ServiceValidationError) as raised:
        await service(
            hass, "play_media", eid, context=Context(user_id=user.id),
            media_content_type=kind, media_content_id=ident,
        )  # fmt: skip
    assert raised.value.translation_key == "unauthorized"
    assert kodi_sim.writes_of("Player.Open") == []


async def test_an_administrator_an_automation_and_open_admin_may(
    hass, hass_admin_user, kodi_sim, kodi_entry, eid
):
    path = "/storage/videos/film.mkv"
    for context in (Context(user_id=hass_admin_user.id), None):
        kodi_sim.writes.clear()
        await service(
            hass, "play_media", eid, context=context,
            media_content_type="file", media_content_id=path,
        )  # fmt: skip
        assert kodi_sim.writes_of("Player.Open") == [{"item": {"file": path}}]
    hass.config_entries.async_update_entry(
        kodi_entry, options={**kodi_entry.options, "open_admin": True}
    )
    await hass.async_block_till_done()
    eid = entity_id(hass, kodi_entry, MP, "player")
    user = await plain_user(hass)
    kodi_sim.writes.clear()
    await service(
        hass, "play_media", eid, context=Context(user_id=user.id),
        media_content_type="file", media_content_id=path,
    )  # fmt: skip
    assert kodi_sim.writes_of("Player.Open") == [{"item": {"file": path}}]


async def test_a_plain_user_can_play_addon_and_library_items(hass, eid, kodi_sim):
    user = await plain_user(hass)
    context = Context(user_id=user.id)
    await service(hass, "play_media", eid, context=context, media_content_type="movie",
                  media_content_id="268")  # fmt: skip
    await service(hass, "play_media", eid, context=context, media_content_type="file",
                  media_content_id=ADDON["file"])  # fmt: skip
    assert len(kodi_sim.writes_of("Player.Open")) == 2


# --- turning on and off ----------------------------------------------------------------


async def test_turn_on_fires_the_trigger_event_only(hass, eid, kodi_sim):
    events = []
    hass.bus.async_listen("kodi_remote.turn_on", events.append)
    await service(hass, "turn_on", eid)
    await hass.async_block_till_done()
    assert [e.data for e in events] == [{"entity_id": eid}]
    assert kodi_sim.writes == []


async def test_turn_on_sends_a_magic_packet_with_the_event_when_a_mac_is_set(
    hass, kodi_entry, eid, monkeypatch
):
    sent = []

    async def fake_send(mac, broadcast, port):
        sent.append((mac, broadcast, port))

    monkeypatch.setattr("custom_components.kodi_remote.entity.send_magic_packet", fake_send)
    hass.config_entries.async_update_entry(
        kodi_entry, options={**kodi_entry.options, "wake_mac": "02:00:00:00:00:01"}
    )
    await hass.async_block_till_done()  # the entry reloads when its options change
    events = []
    hass.bus.async_listen("kodi_remote.turn_on", events.append)
    await service(hass, "turn_on", eid)
    await hass.async_block_till_done()
    assert sent == [(bytes.fromhex("020000000001"), "255.255.255.255", 9)]
    assert len(events) == 1  # the normal on command is still sent


async def test_turn_on_uses_the_broadcast_address_option(hass, kodi_entry, eid, monkeypatch):
    sent = []

    async def fake_send(mac, broadcast, port):
        sent.append(broadcast)

    monkeypatch.setattr("custom_components.kodi_remote.entity.send_magic_packet", fake_send)
    hass.config_entries.async_update_entry(
        kodi_entry,
        options={**kodi_entry.options, "wake_mac": "020000000001", "wake_broadcast": "192.0.2.255"},
    )
    await hass.async_block_till_done()
    await service(hass, "turn_on", eid)
    assert sent == ["192.0.2.255"]


async def test_turn_on_without_a_mac_sends_no_packet(hass, eid, monkeypatch):
    async def boom(*args):
        raise AssertionError("no packet without wake_mac")

    monkeypatch.setattr("custom_components.kodi_remote.entity.send_magic_packet", boom)
    await service(hass, "turn_on", eid)


async def test_a_failed_packet_is_reported_but_the_event_still_fires(
    hass, kodi_entry, eid, monkeypatch
):
    from homeassistant.exceptions import ServiceValidationError  # noqa: PLC0415

    async def fail(*args):
        raise OSError("network is unreachable")

    monkeypatch.setattr("custom_components.kodi_remote.entity.send_magic_packet", fail)
    hass.config_entries.async_update_entry(
        kodi_entry, options={**kodi_entry.options, "wake_mac": "020000000001"}
    )
    await hass.async_block_till_done()
    events = []
    hass.bus.async_listen("kodi_remote.turn_on", events.append)
    with pytest.raises(ServiceValidationError):
        await service(hass, "turn_on", eid)
    await hass.async_block_till_done()
    assert len(events) == 1


async def test_turn_off_fires_the_event_and_does_what_the_option_says(
    hass, kodi_sim, kodi_entry, eid
):
    events = []
    hass.bus.async_listen("kodi_remote.turn_off", events.append)
    await service(hass, "turn_off", eid)
    await hass.async_block_till_done()
    assert len(events) == 1
    assert kodi_sim.writes == []  # the default is `none`
    hass.config_entries.async_update_entry(
        kodi_entry, options={**kodi_entry.options, "turn_off_action": "reboot"}
    )
    await hass.async_block_till_done()
    await service(hass, "turn_off", entity_id(hass, kodi_entry, MP, "player"))
    assert len(kodi_sim.writes_of("System.Reboot")) == 1


async def test_a_trigger_listing_and_firing(hass, eid, kodi_entry):
    from custom_components.kodi_remote import device_trigger  # noqa: PLC0415

    entity = er.async_get(hass).async_get(eid)
    triggers = await device_trigger.async_get_triggers(hass, entity.device_id)
    types = {(t["entity_id"] == entity.id, t["type"]) for t in triggers}
    assert {(True, "turn_on"), (True, "turn_off")} <= types
    assert len(triggers) == 4  # the media player and the remote, two each
    fired = []
    remove = await device_trigger.async_attach_trigger(
        hass,
        {"type": "turn_on", "entity_id": entity.id, "device_id": entity.device_id,
         "domain": "kodi_remote", "platform": "device"},
        lambda variables, _context=None: fired.append(variables),
        {"trigger_data": {"id": "t"}},
    )  # fmt: skip
    await service(hass, "turn_on", eid)
    await hass.async_block_till_done()
    assert len(fired) == 1
    remove()


# --- offline and unload ----------------------------------------------------------------


async def test_off_when_kodi_goes_away_and_back(hass, kodi_sim, eid):
    await kodi_sim.stop()
    await settle(lambda: hass.states.get(eid).state == "off", timeout=15)
    assert hass.states.get(eid).state == "off"  # `off`, not `unavailable`
    assert "volume_level" not in hass.states.get(eid).attributes


async def test_unloading_removes_the_entities_and_the_listeners(hass, kodi_sim):
    entry = await setup_kodi(hass, kodi_sim)
    coordinator = hass.data["kodi_remote"][entry.entry_id]
    eid = entity_id(hass, entry, MP, "player")
    assert hass.states.get(eid).state == "idle"
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(eid).state == "unavailable"
    assert not coordinator._listeners  # nothing is left listening on the box
    assert entry.entry_id not in hass.data["kodi_remote"]


async def test_setup_cleans_up_when_the_platforms_fail(hass, kodi_sim, monkeypatch):
    seen = {}

    async def boom(entry, platforms):
        seen["coordinator"] = hass.data["kodi_remote"][entry.entry_id]
        raise RuntimeError("platforms failed")

    monkeypatch.setattr(hass.config_entries, "async_forward_entry_setups", boom)
    entry = MockConfigEntry(
        domain="kodi_remote",
        unique_id="mac-2",
        data={"host": kodi_sim.host, "port": kodi_sim.port, "ssl": False,
              "username": kodi_sim.username, "password": kodi_sim.password,
              "ws_port": kodi_sim.ws_port},
    )  # fmt: skip
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.entry_id not in hass.data["kodi_remote"]
    assert seen["coordinator"]._push is None  # the websocket was closed


# --- the picture ------------------------------------------------------------------------


async def test_the_picture_comes_through_the_proxy_and_the_cache(
    hass, hass_client, eid, kodi_sim, kodi_entry
):
    await play_film(hass, eid, kodi_sim)
    state = hass.states.get(eid)
    picture = state.attributes["entity_picture"]
    assert picture.startswith(f"/api/media_player_proxy/{eid}")
    client = await hass_client()
    response = await client.get(picture)
    assert response.status == 200
    assert (await response.read()).startswith(b"\x89PNG")
    assert len(kodi_sim.image_requests) == 1
    again = await client.get(picture)  # served from the box's picture cache
    assert again.status == 200
    assert len(kodi_sim.image_requests) == 1
    entity = hass.data["media_player"].get_entity(eid)
    assert entity.media_image_hash == entity.media_image_hash
    assert hass.data["kodi_remote"][kodi_entry.entry_id].is_issued(entity._kodi_picture())


async def test_no_picture_when_nothing_plays(hass, eid):
    entity = hass.data["media_player"].get_entity(eid)
    assert entity.media_image_hash is None
    assert await entity.async_get_media_image() == (None, None)
    assert "entity_picture" not in hass.states.get(eid).attributes


# --- browse and search ------------------------------------------------------------------


@pytest.fixture
async def ws(hass, hass_ws_client, kodi_entry):
    return await hass_ws_client(hass)


@pytest.fixture
async def user_ws(hass, hass_ws_client, kodi_entry):
    user = await plain_user(hass)
    refresh = await hass.auth.async_create_refresh_token(user, "https://example.com/")
    return await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))


async def browse(ws, eid, content_id=None, content_type=None):
    message = {"type": "media_player/browse_media", "entity_id": eid}
    if content_id is not None:
        message["media_content_id"] = content_id
    if content_type is not None:
        message["media_content_type"] = content_type
    await ws.send_json_auto_id(message)
    return await ws.receive_json()


async def test_the_root_lists_the_kodi_folders(ws, eid):
    answer = await browse(ws, eid)
    assert answer["success"], answer
    root = answer["result"]
    assert root["can_expand"] is True
    assert root["can_search"] is True
    ids = [c["media_content_id"] for c in root["children"]]
    assert "videodb://movies/titles/" in ids
    assert "kodi://continue" in ids
    assert all(c["can_expand"] and c["media_content_type"] == "directory" for c in root["children"])


async def test_a_library_folder_gives_playable_items_with_signed_pictures(
    hass, ws, eid, kodi_sim, hass_client_no_auth
):
    answer = await browse(ws, eid, "videodb://movies/titles/", "directory")
    assert answer["success"], answer
    children = answer["result"]["children"]
    assert children
    movie = children[0]
    assert movie["media_content_type"] == "movie"
    assert movie["media_content_id"].isdigit()
    assert (movie["can_play"], movie["can_expand"]) == (True, False)
    with_art = next(c for c in children if c["thumbnail"])
    assert with_art["thumbnail"].startswith("/api/kodi_remote/image/")
    client = await hass_client_no_auth()
    assert (await client.get(with_art["thumbnail"])).status == 200
    # what the browser hands back to play_media is what a movie id is
    await service(
        hass, "play_media", eid, media_content_type=movie["media_content_type"],
        media_content_id=movie["media_content_id"],
    )  # fmt: skip
    assert kodi_sim.writes_of("Player.Open")[-1] == {
        "item": {"movieid": int(movie["media_content_id"])}
    }


async def test_an_addon_folder_gives_folders_files_and_actions(ws, eid):
    answer = await browse(ws, eid, "plugin://plugin.video.jellyfin/", "directory")
    children = answer["result"]["children"]
    actions = [c for c in children if c["media_content_type"] == "action"]
    assert actions
    assert all(not c["can_play"] and not c["can_expand"] for c in actions)
    folders = [c for c in children if c["can_expand"]]
    assert folders
    family = (
        "plugin://plugin.video.jellyfin/?id=item-0699&mode=browse&type=homevideos"
        "&folder=item-0699&server=None"
    )
    videos = await browse(ws, eid, family, "directory")
    video = next(c for c in videos["result"]["children"] if c["title"] == "Family video 1")
    assert video["media_content_type"] == "file"
    assert video["media_content_id"].startswith("plugin://plugin.video.jellyfin/")
    assert video["can_play"] is True


@pytest.mark.parametrize(
    "path", ["special://home/", "/storage/", "file:///storage/", "zip://%2fstorage%2fa.zip/", "a/b"]
)
async def test_a_plain_user_cannot_browse_the_file_system(user_ws, eid, kodi_sim, path):
    answer = await browse(user_ws, eid, path, "directory")
    assert answer["success"] is False
    assert "administrators" in answer["error"]["message"] or "unauthorized" in str(answer["error"])
    assert [c for c in kodi_sim.calls if c.method == "Files.GetDirectory"] == []


async def test_an_administrator_may_browse_a_system_path(ws, eid, kodi_sim):
    await browse(ws, eid, "special://home/", "directory")  # the simulator may not know it
    asked = [c.params["directory"] for c in kodi_sim.calls if c.method == "Files.GetDirectory"]
    assert asked == ["special://home/"]


async def test_a_plain_user_may_browse_the_library_and_add_ons(user_ws, eid):
    for path in ("videodb://movies/titles/", "plugin://plugin.video.jellyfin/"):
        answer = await browse(user_ws, eid, path, "directory")
        assert answer["success"], answer


async def test_a_long_folder_says_how_many_are_not_shown(ws, eid, monkeypatch):
    monkeypatch.setattr("custom_components.kodi_remote.media_player.MAX_FOLDER_ITEMS", 3)
    answer = await browse(ws, eid, "videodb://movies/titles/", "directory")
    result = answer["result"]
    assert len(result["children"]) == 3
    assert result["not_shown"] > 0


async def test_browse_without_a_connection_is_not_open_to_a_plain_user(hass, eid, kodi_entry):
    # Called as code (no websocket) by a context of a plain user: the same refusal.
    user = await plain_user(hass)
    entity = hass.data["media_player"].get_entity(eid)
    entity.async_set_context(Context(user_id=user.id))
    with pytest.raises(ServiceValidationError) as raised:
        await entity.async_browse_media("directory", "special://home/")
    assert raised.value.translation_key == "unauthorized"


async def search(ws, eid, **fields):
    await ws.send_json_auto_id({"type": "media_player/search_media", "entity_id": eid, **fields})
    return await ws.receive_json()


async def test_search_media_finds_library_items(ws, eid, kodi_sim):
    title = kodi_sim.store.results("VideoLibrary.GetMovies")[0]["movies"][0]["title"]
    answer = await search(ws, eid, search_query=title.split()[0])
    assert answer["success"], answer
    found = answer["result"]["result"]
    assert any(c["title"] == title for c in found)
    movies = [c for c in found if c["media_content_type"] == "movie"]
    assert movies
    only = await search(ws, eid, search_query=title.split()[0], media_filter_classes=["movie"])
    assert {c["media_content_type"] for c in only["result"]["result"]} == {"movie"}
    nothing = await search(ws, eid, search_query="zzzzqqqq")
    assert nothing["result"]["result"] == []


@pytest.mark.parametrize("query", ["", "   ", "x" * 101])
async def test_search_media_refuses_a_bad_query(ws, eid, query):
    answer = await search(ws, eid, search_query=query)
    assert answer["success"] is False


# --- media-source ids ------------------------------------------------------------------


def resolves_to(monkeypatch, url):
    from homeassistant.components.media_source import PlayMedia  # noqa: PLC0415

    async def resolve(hass, media_id, entity_id=None):
        return PlayMedia(url, "video/mp4")

    monkeypatch.setattr(
        "custom_components.kodi_remote.media_player.media_source.async_resolve_media", resolve
    )


async def test_a_media_source_id_is_resolved_and_played(hass, eid, kodi_sim, monkeypatch):
    resolves_to(monkeypatch, "http://example.invalid/clip.mp4")
    await service(
        hass, "play_media", eid, media_content_type="video",
        media_content_id="media-source://media_source/local/clip.mp4",
    )  # fmt: skip
    assert kodi_sim.writes_of("Player.Open") == [
        {"item": {"file": "http://example.invalid/clip.mp4"}}
    ]


async def test_a_relative_resolved_url_becomes_an_absolute_one(hass, eid, kodi_sim, monkeypatch):
    resolves_to(monkeypatch, "/media/local/clip.mp4?authSig=abc")
    hass.config.internal_url = "http://192.0.2.5:8123"
    await service(
        hass, "play_media", eid, media_content_type="video",
        media_content_id="media-source://media_source/local/clip.mp4",
    )  # fmt: skip
    opened = kodi_sim.writes_of("Player.Open")[-1]["item"]["file"]
    assert opened.startswith("http://192.0.2.5:8123/media/local/clip.mp4")


async def test_an_unresolvable_media_source_id_is_an_error(hass, eid, kodi_sim):
    from homeassistant.setup import async_setup_component  # noqa: PLC0415

    assert await async_setup_component(hass, "media_source", {})
    with pytest.raises(HomeAssistantError):
        await service(
            hass, "play_media", eid, media_content_type="video",
            media_content_id="media-source://no_such_source/x.mp4",
        )  # fmt: skip
    assert kodi_sim.writes == []


async def test_a_media_source_id_without_the_component_is_an_error(hass, eid, kodi_sim):
    assert "media_source" not in hass.config.components
    with pytest.raises(HomeAssistantError):
        await service(
            hass, "play_media", eid, media_content_type="video",
            media_content_id="media-source://media_source/local/clip.mp4",
        )  # fmt: skip
    assert kodi_sim.writes == []


async def test_the_resolved_url_gets_the_system_path_check(hass, eid, kodi_sim, monkeypatch):
    resolves_to(monkeypatch, "file:///storage/videos/film.mkv")
    user = await plain_user(hass)
    with pytest.raises(ServiceValidationError) as raised:
        await service(
            hass, "play_media", eid, context=Context(user_id=user.id),
            media_content_type="video",
            media_content_id="media-source://media_source/local/clip.mp4",
        )  # fmt: skip
    assert raised.value.translation_key == "unauthorized"
    assert kodi_sim.writes_of("Player.Open") == []
