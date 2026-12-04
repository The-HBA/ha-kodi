# ruff: noqa: PLR0917
"""The actions: `call_method` (response, event, admin only), play, text, search, subtitles.

Every action runs on a media player entity; the same call is also made by device, by a plain
user and by an administrator, since the target can be named in more than one way. Where the
simulator's behaviour is a guess (window changes, `Player.Open` of folders) the tests check the
Kodi call and not the effect.
"""

from __future__ import annotations

from homeassistant.components.media_player import DOMAIN as MEDIA_PLAYER
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError, Unauthorized
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
import voluptuous as vol

from .helpers import ADDON, entity_id, plain_user, settle

DOMAIN = "kodi_remote"
COM = "service.subtitles.opensubtitles-com"
DOWNLOAD = f"plugin://{COM}/?action=download&id=8370539&language=Arabic"
NAMES = (
    "call_method", "play_item", "add_to_playlist", "send_text", "execute_action",
    "activate_window", "search", "search_subtitles", "load_subtitle",
)  # fmt: skip


@pytest.fixture
def eid(hass, kodi_entry):
    return entity_id(hass, kodi_entry, MEDIA_PLAYER, "player")


@pytest.fixture
def device_id(hass, eid):
    return er.async_get(hass).async_get(eid).device_id


async def act(hass, name, *, target=None, context=None, response=False, **data):
    return await hass.services.async_call(
        DOMAIN, name, {**(target or {}), **data}, blocking=True, context=context,
        return_response=response,
    )  # fmt: skip


@pytest.fixture
def at(eid):
    return {ATTR_ENTITY_ID: eid}


async def playing(hass, eid, kodi_sim):
    await hass.services.async_call(
        MEDIA_PLAYER, "play_media",
        {ATTR_ENTITY_ID: eid, "media_content_type": "movie", "media_content_id": "268"},
        blocking=True,
    )  # fmt: skip
    await settle(lambda: hass.states.get(eid).state == "playing")


def test_the_registered_actions_match_the_contract(hass):
    from custom_components.kodi_remote.services import SERVICES  # noqa: PLC0415

    assert set(SERVICES) == set(NAMES)


async def test_actions_exist_without_a_box_and_with_one(hass, kodi_entry):
    for name in NAMES:
        assert hass.services.has_service(DOMAIN, name)
    assert hass.services.supports_response(DOMAIN, "call_method").value == "optional"
    assert hass.services.supports_response(DOMAIN, "search").value == "only"
    assert hass.services.supports_response(DOMAIN, "play_item").value == "none"


# --- call_method -----------------------------------------------------------------------


async def test_call_method_answers_and_fires_the_old_event(hass, at, eid, kodi_sim):
    events = []
    hass.bus.async_listen("kodi_remote_call_method_result", events.append)
    answer = await act(
        hass, "call_method", target=at, method="Application.GetProperties",
        properties=["volume"], response=True,
    )  # fmt: skip
    assert answer == {eid: {"result": {"volume": kodi_sim.volume}}}
    await hass.async_block_till_done()
    context = Context()
    await act(
        hass, "call_method", target=at, method="Application.GetProperties",
        properties=["volume"], context=context,
    )  # fmt: skip
    await hass.async_block_till_done()
    assert events[-1].context.id == context.id
    assert [e.data for e in events[:1]] == [
        {
            "entity_id": eid,
            "result": {"volume": kodi_sim.volume},
            "result_ok": True,
            "input": {"method": "Application.GetProperties", "params": {"properties": ["volume"]}},
        }
    ]


async def test_call_method_takes_params_and_other_fields_together(hass, at, kodi_sim):
    await act(
        hass, "call_method", target=at, method="Application.SetVolume",
        params={"volume": 33},
    )  # fmt: skip
    assert kodi_sim.volume == 33
    await act(hass, "call_method", target=at, method="Application.SetMute", mute=True)
    assert kodi_sim.muted is True


async def test_call_method_works_without_asking_for_a_response(hass, at, kodi_sim):
    assert (
        await act(hass, "call_method", target=at, method="Application.SetMute", mute=True) is None
    )


async def test_a_kodi_error_fires_the_event_with_result_ok_false_and_raises(hass, at, eid):
    events = []
    hass.bus.async_listen("kodi_remote_call_method_result", events.append)
    with pytest.raises(HomeAssistantError) as raised:
        await act(hass, "call_method", target=at, method="Application.NoSuchMethod")
    assert raised.value.translation_key == "kodi_error"
    await hass.async_block_till_done()
    assert len(events) == 1
    assert events[0].data["result_ok"] is False
    assert events[0].data["entity_id"] == eid
    assert "message" in events[0].data["result"]


@pytest.mark.parametrize("method", ["nonsense", "Player.", "a.b.c", "Player.GetItem\n", "../x"])
async def test_call_method_checks_the_method_name(hass, at, kodi_sim, method):
    events = []
    hass.bus.async_listen("kodi_remote_call_method_result", events.append)
    with pytest.raises(ServiceValidationError) as raised:
        await act(hass, "call_method", target=at, method=method)
    assert raised.value.translation_key == "invalid_format"
    await hass.async_block_till_done()
    assert events == []
    assert [c for c in kodi_sim.calls if c.method == method] == []


@pytest.mark.parametrize("bad", [5, None, ["Player.GetItem"], {"a": 1}, True])
async def test_call_method_refuses_a_method_that_is_not_text(hass, at, kodi_sim, bad):
    with pytest.raises(vol.Invalid):
        await act(hass, "call_method", target=at, method=bad)
    assert kodi_sim.writes == []


async def test_call_method_is_for_administrators_by_every_way_of_naming_the_box(
    hass, at, eid, device_id, kodi_sim, kodi_entry
):
    user = await plain_user(hass)
    events = []
    hass.bus.async_listen("kodi_remote_call_method_result", events.append)
    context = Context(user_id=user.id)
    for target in (at, {"device_id": device_id}, {"entity_id": [eid]}):
        with pytest.raises((Unauthorized, ServiceValidationError)):
            await act(
                hass, "call_method", target=target, context=context, response=True,
                method="Application.Quit",
            )  # fmt: skip
    # `open_admin` does not open it, as for `kodi_remote/raw`.
    hass.config_entries.async_update_entry(
        kodi_entry, options={**kodi_entry.options, "open_admin": True}
    )
    await hass.async_block_till_done()
    with pytest.raises((Unauthorized, ServiceValidationError)):
        await act(hass, "call_method", target=at, context=context, method="Application.Quit")
    await hass.async_block_till_done()
    assert events == []
    assert kodi_sim.writes_of("Application.Quit") == []


async def test_the_entity_itself_refuses_a_plain_user_too(hass, eid, kodi_entry):
    """The second line of defence, behind the service's own `admin_only`."""
    user = await plain_user(hass)
    entity = hass.data["media_player"].get_entity(eid)
    entity.async_set_context(Context(user_id=user.id))
    with pytest.raises(ServiceValidationError) as raised:
        await entity.require_admin()
    assert raised.value.translation_key == "unauthorized"
    entity.async_set_context(Context(user_id="no-such-user"))
    with pytest.raises(ServiceValidationError):  # a user who is gone is not an administrator
        await entity.require_admin()


async def test_an_administrator_and_an_automation_may_call_a_method(
    hass, at, hass_admin_user, kodi_sim
):
    for context in (Context(user_id=hass_admin_user.id), None):
        answer = await act(
            hass, "call_method", target=at, context=context, response=True,
            method="Application.GetProperties", properties=["volume"],
        )  # fmt: skip
        assert next(iter(answer.values()))["result"] == {"volume": kodi_sim.volume}


# --- play_item and add_to_playlist -----------------------------------------------------


async def test_play_item_by_id_file_and_folder(hass, at, kodi_sim):
    await act(hass, "play_item", target=at, kind="movie", id=268)
    assert kodi_sim.writes_of("Player.Open")[-1] == {"item": {"movieid": 268}}
    await act(hass, "play_item", target=at, file=ADDON["file"])
    assert kodi_sim.writes_of("Player.Open")[-1] == {"item": ADDON}
    folder = "plugin://plugin.video.jellyfin/?id=item-0699&mode=browse&type=homevideos"
    with pytest.raises(HomeAssistantError):  # the simulator cannot open a folder (guess)
        await act(hass, "play_item", target=at, path=folder)
    assert {"item": {"directory": folder}} in [
        c.params for c in kodi_sim.calls if c.method == "Player.Open"
    ]


async def test_play_item_modes_and_resume(hass, at, kodi_sim):
    await act(hass, "play_item", target=at, kind="movie", id=173, resume=True)
    assert kodi_sim.writes_of("Player.Open")[-1]["options"] == {"resume": True}
    await act(hass, "play_item", target=at, kind="movie", id=327, mode="queue")
    await act(hass, "play_item", target=at, kind="movie", id=268, mode="next")
    assert [i["id"] for i in kodi_sim.playlists[1]] == [173, 268, 327]


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"kind": "movie"},
        {"id": 5},
        {"kind": "movie", "id": 5, "file": "plugin://x/"},
        {"file": "plugin://x/", "path": "plugin://y/"},
        {"kind": "nonsense", "id": 5},
        {"kind": "movie", "id": -1},
        {"kind": "movie", "id": True},
        {"kind": "movie", "id": 1.5},
        {"kind": "movie", "id": "abc"},
        {"file": 5},
        {"file": ""},
        {"file": ["plugin://x/"]},
        {"path": {"a": 1}},
        {"file": "x" * 3000},
        {"kind": "movie", "id": 5, "mode": "later"},
        {"kind": "movie", "id": 5, "resume": "yes"},
    ],
)
async def test_play_item_refuses_what_is_not_one_reference(hass, at, kodi_sim, fields):
    with pytest.raises((vol.Invalid, ServiceValidationError)):
        await act(hass, "play_item", target=at, **fields)
    assert kodi_sim.writes == []


async def test_play_item_accepts_an_id_given_as_digits(hass, at, kodi_sim):
    await act(hass, "play_item", target=at, kind="movie", id="268")
    assert kodi_sim.writes_of("Player.Open")[-1] == {"item": {"movieid": 268}}


SYSTEM = [
    {"file": "/storage/videos/film.mkv"},
    {"path": "/storage/"},
    {"path": "special://home/"},
    {"file": "file:///storage/film.mkv"},
    {"file": "zip://%2fstorage%2ffilm.zip/"},
    {"path": "relative/path"},
]


@pytest.mark.parametrize("fields", SYSTEM)
@pytest.mark.parametrize("name", ["play_item", "add_to_playlist"])
async def test_a_plain_user_cannot_name_the_file_system(
    hass, at, eid, device_id, kodi_sim, name, fields
):
    user = await plain_user(hass)
    for target in (at, {"device_id": device_id}):
        with pytest.raises(ServiceValidationError) as raised:
            await act(hass, name, target=target, context=Context(user_id=user.id), **fields)
        assert raised.value.translation_key == "unauthorized"
    assert kodi_sim.writes == []


async def test_an_administrator_may_play_a_system_file(hass, at, kodi_sim, hass_admin_user):
    await act(
        hass, "play_item", target=at, context=Context(user_id=hass_admin_user.id),
        file="/storage/videos/film.mkv",
    )  # fmt: skip
    assert kodi_sim.writes_of("Player.Open") == [{"item": {"file": "/storage/videos/film.mkv"}}]


async def test_a_plain_user_may_play_library_and_addon_items(hass, at, kodi_sim):
    user = await plain_user(hass)
    context = Context(user_id=user.id)
    await act(hass, "play_item", target=at, context=context, kind="movie", id=268)
    await act(hass, "play_item", target=at, context=context, file=ADDON["file"])
    assert len(kodi_sim.writes_of("Player.Open")) == 2


async def test_add_to_playlist_with_the_built_in_fields(hass, at, eid, kodi_sim):
    """`kodi.add_to_playlist` calls of the built-in integration: type with an id or a name."""
    await playing(hass, eid, kodi_sim)
    movies = kodi_sim.store.results("VideoLibrary.GetMovies")[0]["movies"]
    first, second = [m for m in movies if m["movieid"] != 268][:2]
    await act(
        hass, "add_to_playlist", target=at, media_type="MOVIE", media_id=str(first["movieid"])
    )
    await act(hass, "add_to_playlist", target=at, media_type="movie", media_name=second["title"])
    assert [i["id"] for i in kodi_sim.playlists[1]][-2:] == [first["movieid"], second["movieid"]]
    with pytest.raises(ServiceValidationError):
        await act(
            hass, "add_to_playlist", target=at, media_type="movie", media_name="No such film zz"
        )
    with pytest.raises(ServiceValidationError):
        await act(hass, "add_to_playlist", target=at, media_type="channel", media_id="1")
    with pytest.raises(ServiceValidationError):
        await act(hass, "add_to_playlist", target=at, media_type="movie")


async def test_add_to_playlist_next_and_end(hass, at, eid, kodi_sim):
    await playing(hass, eid, kodi_sim)
    await act(hass, "add_to_playlist", target=at, kind="movie", id=173)
    await act(hass, "add_to_playlist", target=at, kind="movie", id=327, position="end")
    other = next(
        m["movieid"]
        for m in kodi_sim.store.results("VideoLibrary.GetMovies")[0]["movies"]
        if m["movieid"] not in (268, 173, 327)
    )
    await act(hass, "add_to_playlist", target=at, kind="movie", id=other, position="next")
    assert [i["id"] for i in kodi_sim.playlists[1]] == [268, other, 173, 327]
    with pytest.raises(vol.Invalid):
        await act(hass, "add_to_playlist", target=at, kind="movie", id=1, position="middle")


# --- text, actions, windows ------------------------------------------------------------


async def test_send_text_types_into_the_open_keyboard(hass, at, kodi_sim):
    await kodi_sim.open_keyboard("Search")
    await act(hass, "send_text", target=at, text="dune")
    assert kodi_sim.typed == ["dune"]
    assert kodi_sim.keyboard is None
    await kodi_sim.open_keyboard("Search")
    await act(hass, "send_text", target=at, text="du", done=False)
    assert kodi_sim.keyboard.value == "du"


@pytest.mark.parametrize(
    "fields", [{"text": 5}, {"text": ["a"]}, {"text": "x" * 5000}, {}, {"text": "a", "done": "yes"}]
)
async def test_send_text_checks_its_input(hass, at, kodi_sim, fields):
    with pytest.raises(vol.Invalid):
        await act(hass, "send_text", target=at, **fields)
    assert kodi_sim.writes == []


async def test_execute_action(hass, at, kodi_sim):
    await act(hass, "execute_action", target=at, action="screenshot")
    assert kodi_sim.writes_of("Input.ExecuteAction") == [{"action": "screenshot"}]
    with pytest.raises(ServiceValidationError) as raised:
        await act(hass, "execute_action", target=at, action="not_a_kodi_action")
    assert raised.value.translation_key == "invalid_format"
    for bad in ("", "a b", "x;y", 5, None):
        with pytest.raises((vol.Invalid, ServiceValidationError)):
            await act(hass, "execute_action", target=at, action=bad)
    assert len(kodi_sim.writes_of("Input.ExecuteAction")) == 1


async def test_execute_action_power_names_are_for_administrators(hass, at, kodi_sim):
    user = await plain_user(hass)
    for name in ("shutdown", "Reboot", "quit"):
        with pytest.raises(ServiceValidationError) as raised:
            await act(
                hass, "execute_action", target=at, context=Context(user_id=user.id), action=name
            )
        assert raised.value.translation_key == "unauthorized"
    assert kodi_sim.writes == []


async def test_activate_window(hass, at, kodi_sim):
    await act(
        hass, "activate_window", target=at, window="videos", parameters=["videodb://movies/titles/"]
    )
    assert kodi_sim.writes_of("GUI.ActivateWindow") == [
        {"window": "videos", "parameters": ["videodb://movies/titles/"]}
    ]
    await act(hass, "activate_window", target=at, window="home")
    assert kodi_sim.writes_of("GUI.ActivateWindow")[-1] == {"window": "home"}
    for fields in (
        {"window": 5},
        {"window": "home", "parameters": "a"},
        {"window": "home", "parameters": [1]},
    ):
        with pytest.raises(vol.Invalid):
            await act(hass, "activate_window", target=at, **fields)


# --- search ----------------------------------------------------------------------------


async def test_search_returns_the_answer_with_signed_pictures(hass, at, eid, kodi_sim, kodi_entry):
    title = kodi_sim.store.results("VideoLibrary.GetMovies")[0]["movies"][0]["title"]
    word = title.split()[0]
    answer = await act(hass, "search", target=at, query=word, kinds=["movie"], response=True)
    result = answer[eid]
    assert set(result) == {"query", "results", "totals"}
    assert result["query"] == word
    assert set(result["results"]) == {"movie"}
    movie = next(i for i in result["results"]["movie"] if i["title"] == title)
    art = [u for u in movie["art"].values() if u]
    assert art
    coordinator = hass.data[DOMAIN][kodi_entry.entry_id]
    assert all(u.startswith(f"/api/kodi_remote/image/{kodi_entry.entry_id}?u=") for u in art)
    assert coordinator._issued  # the proxy will serve what was handed out


async def test_search_needs_a_response_and_a_valid_query(hass, at, kodi_sim):
    with pytest.raises(ServiceValidationError):
        await act(hass, "search", target=at, query="dune")  # response is required
    for fields in ({"query": ""}, {"query": "x" * 101}, {"query": 5}, {"query": "a", "limit": 0},
                   {"query": "a", "limit": 101}, {"query": "a", "kinds": ["nonsense"]},
                   {"query": "a", "limit": True}):  # fmt: skip
        with pytest.raises(vol.Invalid):
            await act(hass, "search", target=at, response=True, **fields)


async def test_search_limit_is_per_kind(hass, at, eid):
    answer = await act(hass, "search", target=at, query="a", limit=2, response=True)
    assert all(len(v) <= 2 for v in answer[eid]["results"].values())


# --- subtitles -------------------------------------------------------------------------


async def test_search_subtitles_needs_a_playing_video(hass, at):
    with pytest.raises(ServiceValidationError) as raised:
        await act(hass, "search_subtitles", target=at, response=True)
    assert raised.value.translation_key == "no_player"


async def test_search_then_load_a_subtitle(hass, at, eid, kodi_sim):
    await playing(hass, eid, kodi_sim)
    with pytest.raises(ServiceValidationError) as raised:  # not offered by any search yet
        await act(hass, "load_subtitle", target=at, download=DOWNLOAD)
    assert raised.value.translation_key == "invalid_format"
    answer = await act(
        hass, "search_subtitles", target=at, languages=["English", "Arabic"], addons=[COM],
        response=True,
    )  # fmt: skip
    assert answer[eid]["results"]
    assert {a["addon"] for a in answer[eid]["addons"]} == {COM}
    before = len(kodi_sim.player.subtitles)
    loaded = await act(hass, "load_subtitle", target=at, download=DOWNLOAD, response=True)
    assert loaded[eid]["path"].endswith(".srt")
    assert len(kodi_sim.player.subtitles) == before + 1
    assert (
        await act(hass, "load_subtitle", target=at, download=DOWNLOAD) is None
    )  # response optional


@pytest.mark.parametrize(
    "fields",
    [{"languages": [5]}, {"languages": "English"}, {"timeout": 4}, {"timeout": 61},
     {"timeout": "x"}, {"addons": [5]}, {"timeout": True}],
)  # fmt: skip
async def test_search_subtitles_checks_its_input(hass, at, fields):
    with pytest.raises(vol.Invalid):
        await act(hass, "search_subtitles", target=at, response=True, **fields)


@pytest.mark.parametrize("download", ["", 5, ["x"], "x" * 2049])
async def test_load_subtitle_checks_its_input(hass, at, download):
    with pytest.raises(vol.Invalid):
        await act(hass, "load_subtitle", target=at, download=download)


async def test_load_subtitle_takes_only_subtitle_add_on_addresses(hass, at, eid, kodi_sim):
    await playing(hass, eid, kodi_sim)
    for download in (
        "/storage/x.srt",
        "plugin://plugin.video.jellyfin/?mode=reset",
        "http://example.invalid/x",
    ):
        with pytest.raises(ServiceValidationError):
            await act(hass, "load_subtitle", target=at, download=download)
    assert kodi_sim.writes_of("Player.AddSubtitle") == []


# --- errors ----------------------------------------------------------------------------


async def test_kodi_being_off_is_an_error_not_a_crash(hass, at, kodi_sim):
    await kodi_sim.stop()
    with pytest.raises(HomeAssistantError) as raised:
        await act(hass, "send_text", target=at, text="x")
    assert raised.value.translation_key == "kodi_unreachable"
    assert not isinstance(raised.value, ServiceValidationError)


async def test_the_device_target_reaches_the_media_player(hass, device_id, kodi_sim):
    await act(hass, "execute_action", target={"device_id": device_id}, action="screenshot")
    assert kodi_sim.writes_of("Input.ExecuteAction") == [{"action": "screenshot"}]
    assert dr.async_get(hass).async_get(device_id) is not None
