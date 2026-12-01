"""`kodi_remote/play`, `item`, `queue` and `watched`: effects on the simulated box.

The simulator keeps the play queue and the player, and (added for these tests) remembers
what `VideoLibrary.Set*Details` changed. Real Kodi also moves `lastplayed` and the show
counts; that is a guess here, so these tests check the calls and the simple effects.
"""

from __future__ import annotations

import pytest

from .helpers import ADDON, FILM, call, state_where, subscribe

PLAY = "kodi_remote/play"


@pytest.fixture
async def ws(hass, hass_ws_client, kodi_entry):
    return await hass_ws_client(hass)


async def test_play_now_starts_the_item_and_the_state_follows(ws, kodi_entry, kodi_sim):
    _, first = await subscribe(ws, kodi_entry)
    assert first["player"]["state"] == "idle"
    answer = await call(ws, kodi_entry, PLAY, item={"kind": "movie", "id": 268})
    assert answer["success"] is True
    assert answer["result"] == {"playlist": 1, "position": 0}
    assert kodi_sim.writes_of("Player.Open") == [{"item": FILM}]
    state = await state_where(ws, lambda s: s["player"]["state"] == "playing")
    assert state["player"]["item"]["id"] == 268


async def test_play_resume_is_passed_on(ws, kodi_entry, kodi_sim):
    movie = {"kind": "movie", "id": 173}
    await call(ws, kodi_entry, PLAY, item=movie, resume=True)
    assert kodi_sim.writes_of("Player.Open")[-1]["options"] == {"resume": True}
    assert kodi_sim.player.position > 0
    await call(ws, kodi_entry, PLAY, item=movie, resume=False)
    assert kodi_sim.writes_of("Player.Open")[-1]["options"] == {"resume": False}
    assert kodi_sim.player.position == 0


async def test_play_an_addon_item_by_file(ws, kodi_entry, kodi_sim):
    answer = await call(ws, kodi_entry, PLAY, item=ADDON)
    assert answer["result"] == {"playlist": 1, "position": 0}
    assert kodi_sim.writes_of("Player.Open") == [{"item": ADDON}]
    assert kodi_sim.player.item["label"] == "Family video 1"


async def test_next_and_queue_place_the_item(ws, kodi_entry, kodi_sim):
    await call(ws, kodi_entry, PLAY, item={"kind": "movie", "id": 268})
    queued = await call(ws, kodi_entry, PLAY, item={"kind": "movie", "id": 327}, mode="queue")
    assert queued["result"] == {"playlist": 1, "position": 1}
    nxt = await call(ws, kodi_entry, PLAY, item={"kind": "movie", "id": 173}, mode="next")
    assert nxt["result"] == {"playlist": 1, "position": 1}
    assert [i["id"] for i in kodi_sim.playlists[1]] == [268, 173, 327]
    assert kodi_sim.player.item["id"] == 268
    queue = await call(ws, kodi_entry, "kodi_remote/queue")
    assert queue["success"] is True
    assert queue["result"]["playlist"] == 1
    assert queue["result"]["position"] == 0
    assert [i["id"] for i in queue["result"]["items"]] == [268, 173, 327]
    assert queue["result"]["items"][0]["art"]["poster"].startswith("/api/kodi_remote/image/")


async def test_the_queue_of_an_idle_box_is_empty(ws, kodi_entry):
    answer = await call(ws, kodi_entry, "kodi_remote/queue")
    assert answer["result"] == {"playlist": 1, "position": None, "items": []}


async def test_play_errors(ws, kodi_entry, kodi_sim):
    unknown = await call(ws, kodi_entry, PLAY, item={"kind": "movie", "id": 999999})
    assert unknown["error"]["code"] == "not_found"
    for item in (
        {},
        {"kind": "movie"},
        {"kind": "nonsense", "id": 1},
        {"kind": "movie", "id": 1, "file": "x"},
        {"kind": "movie", "id": "1"},
    ):
        answer = await call(ws, kodi_entry, PLAY, item=item)
        assert answer["error"]["code"] == "invalid_format", item
    bad_mode = await call(ws, kodi_entry, PLAY, item=FILM, mode="later")
    assert bad_mode["error"]["code"] == "invalid_format"
    bad_resume = await call(ws, kodi_entry, PLAY, item={"kind": "movie", "id": 1}, resume="yes")
    assert bad_resume["error"]["code"] == "invalid_format"
    assert kodi_sim.player is None


SYSTEM_REFS = [
    {"path": "/storage/source-2/"},
    {"path": "Special://home/"},
    {"path": "zip://%2fetc/"},
    {"file": "special://home/x.mkv"},
    {"file": "/storage/x.mkv"},
    {"file": " special://home/x.mkv"},
    {"file": "stack:///storage/a.mkv , /storage/b.mkv"},
    {"file": "multipath://special%3a%2f%2fhome%2f/"},
    {"file": "../x.mkv"},
    {"file": "udf://%2fstorage%2fa.iso/"},
]


@pytest.mark.parametrize("ref", SYSTEM_REFS)
async def test_file_system_refs_are_for_administrators(  # noqa: PLR0917
    hass, hass_ws_client, hass_read_only_access_token, kodi_entry, kodi_sim, ref
):
    user = await hass_ws_client(hass, hass_read_only_access_token)
    for command, fields in (
        (PLAY, {}),
        ("kodi_remote/item", {}),
        ("kodi_remote/watched", {"watched": True}),
    ):
        answer = await call(user, kodi_entry, command, item=ref, **fields)
        assert answer["error"]["code"] == "unauthorized", (command, ref)
    assert kodi_sim.writes_of("Player.Open") == []
    assert not [c for c in kodi_sim.calls if c.method == "Files.GetFileDetails"]
    admin = await hass_ws_client(hass)
    answer = await call(admin, kodi_entry, PLAY, item=ref)
    assert answer["success"] or answer["error"]["code"] != "unauthorized"


async def test_item_details(ws, kodi_entry, hass_client_no_auth, hass):
    answer = await call(ws, kodi_entry, "kodi_remote/item", item={"kind": "episode", "id": 1303})
    assert answer["success"] is True
    item = answer["result"]["item"]
    assert item["title"] == "Pretend Like It's the First Time"
    assert item["plot"].startswith("A moment of darkness")
    assert item["cast"][0]["name"] == "Hailee Steinfeld"
    assert item["cast"][0]["thumb"].startswith("/api/kodi_remote/image/")
    assert item["streams"]["audio"][0]["codec"]
    assert len(item["streams"]["subtitle"]) == 36
    assert item["art"]["poster"].startswith("/api/kodi_remote/image/")
    client = await hass_client_no_auth()
    assert (await client.get(item["cast"][0]["thumb"])).status == 200
    show = await call(ws, kodi_entry, "kodi_remote/item", item={"kind": "tvshow", "id": 12})
    assert (show["result"]["item"]["episodes"], show["result"]["item"]["watched_episodes"]) == (
        18,
        11,
    )
    file = await call(ws, kodi_entry, "kodi_remote/item", item=ADDON)
    assert file["result"]["item"]["title"] == "Family video 1"


async def test_item_not_found(ws, kodi_entry):
    answer = await call(ws, kodi_entry, "kodi_remote/item", item={"kind": "movie", "id": 999999})
    assert answer["error"]["code"] == "not_found"
    answer = await call(ws, kodi_entry, "kodi_remote/item", item={"file": "plugin://x/?nothing"})
    assert answer["error"]["code"] == "not_found"


async def test_watched_changes_the_item_and_reads_it_back(ws, kodi_entry, kodi_sim):
    movie = {"kind": "movie", "id": 173}
    before = await call(ws, kodi_entry, "kodi_remote/item", item=movie)
    assert before["result"]["item"]["resume"] is not None
    answer = await call(ws, kodi_entry, "kodi_remote/watched", item=movie, watched=True)
    assert answer["success"] is True
    assert answer["result"]["item"]["watched"] is True
    assert answer["result"]["item"]["resume"] is None
    assert kodi_sim.writes_of("VideoLibrary.SetMovieDetails") == [
        {"movieid": 173, "playcount": 1, "resume": {"position": 0, "total": 0}}
    ]
    again = await call(ws, kodi_entry, "kodi_remote/watched", item=movie, watched=False)
    assert again["result"]["item"]["watched"] is False


async def test_watched_errors(ws, kodi_entry, kodi_sim):
    unknown = await call(
        ws, kodi_entry, "kodi_remote/watched", item={"kind": "movie", "id": 999999}, watched=True
    )
    assert unknown["error"]["code"] == "not_found"
    refused = await call(
        ws, kodi_entry, "kodi_remote/watched", item={"kind": "artist", "id": 7}, watched=True
    )
    assert refused["error"]["code"] == "not_supported"
    missing = await call(ws, kodi_entry, "kodi_remote/watched", item=FILM)
    assert missing["error"]["code"] == "invalid_format"
    assert kodi_sim.writes == []
