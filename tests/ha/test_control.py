"""`kodi_remote/control`: every action of the fixed list, its checks and its errors.

Which Kodi calls an action makes is checked from the simulator's list of writes. The
simulator checks parameters against Kodi's own description (introspect), so a wrong call
fails here too. How real Kodi reacts to a write that was never recorded (audio delay, view
mode, queue edits, window changes) is not known; those tests check the call, not the effect.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from custom_components.kodi_remote.websocket import ADMIN, ALWAYS_ADMIN, USER, is_allowed

from .helpers import ADDON, FILM, control, state_where, subscribe

PLAYER_ACTIONS = [
    ("play_pause", None),
    ("stop", None),
    ("next", None),
    ("previous", None),
    ("seek", {"position": 30}),
    ("speed", 2),
    ("audio_stream", 1),
    ("subtitle", 2),
    ("subtitles_on", False),
    ("audio_delay", 0.5),
    ("view_mode", "zoom"),
    ("repeat", "all"),
    ("shuffle", True),
    ("queue_play", 0),
]


@pytest.fixture
async def ws(hass, hass_ws_client, kodi_entry):
    return await hass_ws_client(hass)


@pytest.mark.parametrize(("action", "value"), PLAYER_ACTIONS)
async def test_player_actions_need_a_player(ws, kodi_entry, kodi_sim, action, value):
    answer = await control(ws, kodi_entry, action, value=value)
    assert answer["success"] is False
    assert answer["error"]["code"] == "no_player"
    assert kodi_sim.writes == []


@pytest.mark.parametrize(
    ("action", "method"),
    [
        ("up", "Input.Up"),
        ("down", "Input.Down"),
        ("left", "Input.Left"),
        ("right", "Input.Right"),
        ("select", "Input.Select"),
        ("back", "Input.Back"),
        ("home", "Input.Home"),
        ("info", "Input.Info"),
        ("context_menu", "Input.ContextMenu"),
        ("osd", "Input.ShowOSD"),
    ],
)
async def test_navigation_needs_no_player(ws, kodi_entry, kodi_sim, action, method):
    answer = await control(ws, kodi_entry, action)
    assert answer["success"] is True
    assert answer["result"] == {}
    assert [w.method for w in kodi_sim.writes] == [method]


async def test_fullscreen_window_and_text(ws, kodi_entry, kodi_sim):
    assert (await control(ws, kodi_entry, "fullscreen"))["success"]
    assert kodi_sim.writes_of("GUI.SetFullscreen") == [{"fullscreen": "toggle"}]
    answer = await control(
        ws, kodi_entry, "activate_window", value={"window": "videos", "parameters": ["a"]}
    )
    assert answer["success"]
    assert kodi_sim.writes_of("GUI.ActivateWindow") == [{"window": "videos", "parameters": ["a"]}]
    assert kodi_sim.window[0] == 10025

    await kodi_sim.open_keyboard("Search")
    answer = await control(ws, kodi_entry, "send_text", value={"text": "dune"})
    assert answer["success"]
    assert kodi_sim.writes_of("Input.SendText") == [{"text": "dune", "done": True}]
    assert kodi_sim.typed == ["dune"]  # done defaults to true, so the keyboard closed
    assert kodi_sim.keyboard is None


async def test_send_text_without_finishing(ws, kodi_entry, kodi_sim):
    await kodi_sim.open_keyboard("Search")
    answer = await control(ws, kodi_entry, "send_text", value={"text": "du", "done": False})
    assert answer["success"]
    assert kodi_sim.keyboard is not None
    assert kodi_sim.keyboard.value == "du"


async def test_volume_and_mute_need_no_player(ws, kodi_entry, kodi_sim):
    assert (await control(ws, kodi_entry, "volume_set", value=30))["success"]
    assert kodi_sim.volume == 30
    assert (await control(ws, kodi_entry, "volume_up"))["success"]
    assert kodi_sim.volume == 31
    assert (await control(ws, kodi_entry, "volume_down"))["success"]
    assert kodi_sim.volume == 30
    assert (await control(ws, kodi_entry, "mute"))["success"]
    assert kodi_sim.muted is True
    assert (await control(ws, kodi_entry, "mute", value=False))["success"]
    assert kodi_sim.muted is False
    assert kodi_sim.writes_of("Application.SetMute") == [{"mute": "toggle"}, {"mute": False}]


async def test_transport_on_a_playing_film(ws, kodi_entry, kodi_sim, kodi_client):
    await kodi_client.call("Player.Open", item=FILM)
    player = kodi_sim.player

    assert (await control(ws, kodi_entry, "play_pause"))["success"]
    assert player.speed == 0
    assert (await control(ws, kodi_entry, "play_pause"))["success"]
    assert player.speed == 1

    assert (await control(ws, kodi_entry, "seek", value={"position": 3725.5}))["success"]
    assert kodi_sim.writes_of("Player.Seek")[-1]["value"] == {
        "time": {"hours": 1, "minutes": 2, "seconds": 5, "milliseconds": 500}
    }
    assert (await control(ws, kodi_entry, "seek", value={"percentage": 50}))["success"]
    assert kodi_sim.writes_of("Player.Seek")[-1]["value"] == {"percentage": 50.0}
    assert (await control(ws, kodi_entry, "seek", value={"step": "big_forward"}))["success"]
    assert kodi_sim.writes_of("Player.Seek")[-1]["value"] == {"step": "bigforward"}
    assert (await control(ws, kodi_entry, "seek", value={"seconds": -10}))["success"]
    assert kodi_sim.writes_of("Player.Seek")[-1]["value"] == {"seconds": -10}

    assert (await control(ws, kodi_entry, "speed", value=2))["success"]
    assert player.speed == 2
    assert (await control(ws, kodi_entry, "speed", value=1))["success"]

    assert (await control(ws, kodi_entry, "stop"))["success"]
    assert kodi_sim.player is None


async def test_streams_and_display(ws, kodi_entry, kodi_sim, kodi_client):
    await kodi_client.call("Player.Open", item=FILM)
    player = kodi_sim.player
    assert (await control(ws, kodi_entry, "audio_stream", value=1))["success"]
    assert player.audio == 1
    assert (await control(ws, kodi_entry, "audio_stream", value="next"))["success"]
    assert kodi_sim.writes_of("Player.SetAudioStream")[-1] == {"playerid": 1, "stream": "next"}
    last = player.subtitles[-1]["index"]
    assert (await control(ws, kodi_entry, "subtitle", value=last))["success"]
    assert kodi_sim.writes_of("Player.SetSubtitle")[-1] == {
        "playerid": 1,
        "subtitle": last,
        "enable": True,
    }
    assert player.subtitle == last
    assert player.subtitle_on is True
    assert (await control(ws, kodi_entry, "subtitles_on", value=False))["success"]
    assert player.subtitle_on is False
    assert (await control(ws, kodi_entry, "audio_delay", value=0.5))["success"]
    assert kodi_sim.writes_of("Player.SetAudioDelay")[-1] == {"playerid": 1, "offset": 0.5}
    assert (await control(ws, kodi_entry, "view_mode", value="zoom"))["success"]
    assert kodi_sim.writes_of("Player.SetViewMode")[-1] == {"viewmode": "zoom"}
    assert (await control(ws, kodi_entry, "repeat", value="all"))["success"]
    assert player.repeat == "all"
    assert (await control(ws, kodi_entry, "repeat", value="cycle"))["success"]
    assert player.repeat == "off"
    assert (await control(ws, kodi_entry, "shuffle", value=True))["success"]
    assert player.shuffled is True


async def test_next_and_previous_go_to_the_neighbour(ws, kodi_entry, kodi_sim, kodi_client):
    await kodi_client.call("Player.Open", item=FILM)
    # Kodi ignores `next` on the last item: no error either way.
    assert (await control(ws, kodi_entry, "next"))["success"]
    assert (await control(ws, kodi_entry, "previous"))["success"]
    assert [p["to"] for p in kodi_sim.writes_of("Player.GoTo")] == ["next", "previous"]


async def test_queue_actions(ws, kodi_entry, kodi_sim, kodi_client):
    await kodi_client.call("Player.Open", item=FILM)
    for _ in range(3):
        await kodi_client.call("Playlist.Add", playlistid=1, item=ADDON)
    queue = kodi_sim.playlists[1]
    assert len(queue) == 4
    first, last = queue[1], queue[3]

    assert (await control(ws, kodi_entry, "queue_move", value={"from": 1, "to": 3}))["success"]
    assert len(kodi_sim.writes_of("Playlist.Swap")) == 2  # one place at a time
    assert queue[3] is first
    assert (await control(ws, kodi_entry, "queue_move", value={"from": 3, "to": 1}))["success"]
    assert queue[1] is first
    assert queue[3] is last

    assert (await control(ws, kodi_entry, "queue_remove", value=2))["success"]
    assert kodi_sim.writes_of("Playlist.Remove") == [{"playlistid": 1, "position": 2}]
    assert len(queue) == 3
    assert (await control(ws, kodi_entry, "queue_play", value=1))["success"]
    assert kodi_sim.player.queue_position == 1
    assert (await control(ws, kodi_entry, "queue_clear"))["success"]
    assert kodi_sim.writes_of("Playlist.Clear") == [{"playlistid": 1}]
    assert queue == []


async def test_queue_edits_work_with_nothing_playing(ws, kodi_entry, kodi_sim, kodi_client):
    await kodi_client.call("Playlist.Add", playlistid=1, item=ADDON)
    assert (await control(ws, kodi_entry, "queue_clear"))["success"]  # the video queue
    assert kodi_sim.playlists[1] == []


@pytest.mark.parametrize(
    ("action", "value"),
    [
        ("volume_set", 101),
        ("volume_set", -1),
        ("volume_set", "loud"),
        ("volume_set", True),
        ("volume_set", None),
        ("mute", "yes"),
        ("up", 1),
        ("send_text", "plain string"),
        ("send_text", {"text": 5}),
        ("send_text", {"text": "x", "done": "yes"}),
        ("activate_window", {}),
        ("activate_window", {"window": "videos", "parameters": "a"}),
        ("fullscreen", True),
    ],
)
async def test_wrong_values_answer_invalid_format(ws, kodi_entry, kodi_sim, action, value):
    answer = await control(ws, kodi_entry, action, **({} if value is None else {"value": value}))
    assert answer["success"] is False
    assert answer["error"]["code"] == "invalid_format"
    assert kodi_sim.writes == []


@pytest.mark.parametrize(
    ("action", "value"),
    [
        ("seek", {"position": -1}),
        ("seek", {"percentage": 101}),
        ("seek", {"position": 1, "seconds": 2}),
        ("seek", {"step": "huge"}),
        ("seek", 5),
        ("speed", 3),
        ("speed", "2"),
        ("audio_stream", -1),
        ("audio_stream", "last"),
        ("subtitle", True),
        ("subtitles_on", "on"),
        ("audio_delay", 11),
        ("view_mode", "sideways"),
        ("repeat", "twice"),
        ("shuffle", "yes"),
        ("queue_play", -1),
    ],
)
async def test_wrong_values_for_player_actions(  # noqa: PLR0917
    ws, kodi_entry, kodi_sim, kodi_client, action, value
):
    await kodi_client.call("Player.Open", item=FILM)
    answer = await control(ws, kodi_entry, action, value=value)
    assert answer["error"]["code"] == "invalid_format"
    assert kodi_sim.writes_of(f"Player.{action}") == []


async def test_queue_move_needs_both_ends(ws, kodi_entry):
    for value in ({"from": 1}, {"from": 1, "to": "x"}, {"from": 1, "to": 2, "extra": 3}, 4):
        answer = await control(ws, kodi_entry, "queue_move", value=value)
        assert answer["error"]["code"] == "invalid_format"


async def test_unknown_action_is_refused(ws, kodi_entry, kodi_sim):
    answer = await control(ws, kodi_entry, "reboot")
    assert answer["error"]["code"] == "invalid_format"
    await ws.send_json_auto_id({"type": "kodi_remote/control", "entry_id": kodi_entry.entry_id})
    assert (await ws.receive_json())["error"]["code"] == "invalid_format"
    assert kodi_sim.writes == []


async def test_kodi_errors_use_the_shared_codes(ws, kodi_entry, kodi_sim, kodi_client):
    # Removing a place that is not in the queue: Kodi answers a JSON-RPC error.
    answer = await control(ws, kodi_entry, "queue_remove", value=9)
    assert answer["error"]["code"] == "kodi_error"
    assert answer["error"]["message"]


async def test_kodi_gone_answers_kodi_unreachable(ws, kodi_entry, kodi_sim):
    await kodi_sim.stop()
    answer = await control(ws, kodi_entry, "up")
    assert answer["error"]["code"] == "kodi_unreachable"


async def test_an_unknown_box_is_not_found(ws):
    await ws.send_json_auto_id({"type": "kodi_remote/control", "entry_id": "nope", "action": "up"})
    assert (await ws.receive_json())["error"]["code"] == "not_found"


async def test_a_plain_user_may_control(
    hass, hass_ws_client, hass_read_only_access_token, kodi_entry, kodi_sim
):
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await control(ws, kodi_entry, "up"))["success"]
    assert kodi_sim.writes_of("Input.Up") == [{}]


async def test_a_control_change_reaches_a_subscriber(hass, hass_ws_client, polling_entry, kodi_sim):
    ws = await hass_ws_client(hass)
    await subscribe(ws, polling_entry)
    assert (await control(ws, polling_entry, "volume_set", value=12))["success"]
    state = await state_where(ws, lambda s: s["volume"]["level"] == 12)
    assert state["available"] is True


def _connection(*, admin):
    return SimpleNamespace(user=SimpleNamespace(is_admin=admin))


@pytest.mark.parametrize(
    ("access", "is_admin", "open_admin", "allowed"),
    [
        (USER, False, False, True),
        (USER, True, False, True),
        (ADMIN, False, False, False),
        (ADMIN, True, False, True),
        (ADMIN, False, True, True),  # option open_admin opens the admin commands to everyone
        (ALWAYS_ADMIN, False, False, False),
        (ALWAYS_ADMIN, False, True, False),  # ... but never `raw`
        (ALWAYS_ADMIN, True, False, True),
    ],
)
def test_admin_check(access, is_admin, open_admin, allowed):
    entry = SimpleNamespace(options={"open_admin": open_admin})
    assert is_allowed(_connection(admin=is_admin), entry, access) is allowed
