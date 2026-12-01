"""The audio track and subtitle selects."""

from __future__ import annotations

from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
import pytest

from custom_components.kodi_remote.lib.labels import audio_label, label_map, subtitle_label
from custom_components.kodi_remote.lib.models import Stream

from .helpers import entity_id, settle

MP = "media_player"
SELECT = "select"
UNAVAILABLE = "unavailable"


@pytest.fixture
def audio(hass, kodi_entry):
    return entity_id(hass, kodi_entry, SELECT, "audio_track")


@pytest.fixture
def subtitle(hass, kodi_entry):
    return entity_id(hass, kodi_entry, SELECT, "subtitle")


async def pick(hass, eid, option):
    await hass.services.async_call(
        SELECT, "select_option", {ATTR_ENTITY_ID: eid, "option": option}, blocking=True
    )


async def play(hass, kodi_sim, movie="268"):
    await hass.services.async_call(
        MP,
        "play_media",
        {
            ATTR_ENTITY_ID: "media_player.test_kodi",
            "media_content_type": "movie",
            "media_content_id": movie,
        },
        blocking=True,
    )
    await settle(lambda: hass.states.get("media_player.test_kodi").state == "playing")
    await hass.async_block_till_done()
    return kodi_sim.player


async def test_ids_and_nothing_playing(hass, kodi_entry, audio, subtitle):
    assert audio == "select.test_kodi_audio_track"
    for eid, key in ((audio, "audio_track"), (subtitle, "subtitle")):
        entry = er.async_get(hass).async_get(eid)
        assert entry.unique_id == f"{kodi_entry.unique_id}_{key}"
        assert entry.translation_key == key
        assert hass.states.get(eid).state == UNAVAILABLE


async def test_options_and_current_follow_the_item(hass, kodi_sim, audio, subtitle):
    await play(hass, kodi_sim)
    state = hass.states.get(audio)
    assert state.attributes["options"] == [
        "1. English TrueHD 7.1",
        "2. English AC3 5.1",
    ]
    assert state.state == "1. English TrueHD 7.1"
    state = hass.states.get(subtitle)
    assert state.attributes["options"] == [
        "Off",
        "1. English (SDH)",
        "2. French",
        "3. Spanish (Latin American)",
    ]
    assert state.state == "Off"


async def test_selecting_an_audio_track_sends_its_index(hass, kodi_sim, audio):
    player = await play(hass, kodi_sim)
    await pick(hass, audio, "2. English AC3 5.1")
    assert kodi_sim.writes_of("Player.SetAudioStream") == [{"playerid": 1, "stream": 1}]
    assert player.audio == 1
    await settle(lambda: hass.states.get(audio).state == "2. English AC3 5.1")


async def test_selecting_a_subtitle_and_off(hass, kodi_sim, subtitle):
    player = await play(hass, kodi_sim)
    await pick(hass, subtitle, "3. Spanish (Latin American)")
    assert kodi_sim.writes_of("Player.SetSubtitle") == [
        {"playerid": 1, "subtitle": 2, "enable": True}
    ]
    assert player.subtitle == 2
    await settle(lambda: hass.states.get(subtitle).state == "3. Spanish (Latin American)")
    await pick(hass, subtitle, "Off")
    assert kodi_sim.writes_of("Player.SetSubtitle")[-1] == {"playerid": 1, "subtitle": "off"}
    assert player.subtitle_on is False
    await settle(lambda: hass.states.get(subtitle).state == "Off")


async def test_the_options_change_when_the_tracks_change_mid_play(hass, kodi_sim, audio):
    player = await play(hass, kodi_sim)
    coordinator = hass.data["kodi_remote"][next(iter(hass.data["kodi_remote"]))]
    state = coordinator.data
    state.player.audio_streams = [
        Stream(index=0, language="ara", codec="dtshd_ma", channels=6),
        Stream(index=1, language="fre", codec="ac3", channels=2),
    ]
    state.player.current_audio = 1
    coordinator.async_set_updated_data(state)
    await hass.async_block_till_done()
    assert hass.states.get(audio).attributes["options"] == [
        "1. Arabic DTS-HD MA 5.1",
        "2. French AC3 2.0",
    ]
    assert hass.states.get(audio).state == "2. French AC3 2.0"
    await pick(hass, audio, "2. French AC3 2.0")
    assert kodi_sim.writes_of("Player.SetAudioStream") == [{"playerid": 1, "stream": 1}]
    assert player  # still playing


async def test_an_option_that_is_gone_is_refused_and_sends_nothing(hass, kodi_sim, audio):
    await play(hass, kodi_sim)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            SELECT,
            "select_option",
            {ATTR_ENTITY_ID: audio, "option": "9. German AC3 5.1"},
            blocking=True,
        )
    assert kodi_sim.writes_of("Player.SetAudioStream") == []


async def test_a_non_text_option_is_refused(hass, kodi_sim, audio, subtitle):
    await play(hass, kodi_sim)
    kodi_sim.writes.clear()
    for eid in (audio, subtitle):
        entity = hass.data["select"].get_entity(eid)
        for bad in (1, None, ["Off"], {"a": 1}):
            with pytest.raises(ServiceValidationError) as raised:
                await entity.async_select_option(bad)
            assert raised.value.translation_key == "invalid_format"
    assert kodi_sim.writes == []


async def test_off_with_nothing_playing_says_no_player(hass, kodi_entry, kodi_sim, subtitle):
    entity = hass.data["select"].get_entity(subtitle)
    with pytest.raises(ServiceValidationError) as raised:
        await entity.async_select_option("Off")
    assert raised.value.translation_key == "no_player"
    assert kodi_sim.writes == []


async def test_unavailable_again_when_playback_ends(hass, kodi_sim, audio):
    await play(hass, kodi_sim)
    await hass.services.async_call(MP, "media_stop", {ATTR_ENTITY_ID: "media_player.test_kodi"})
    await settle(lambda: hass.states.get(audio).state == UNAVAILABLE)


async def test_a_kodi_error_becomes_a_home_assistant_error(hass, kodi_sim, audio):
    await play(hass, kodi_sim)
    entity = hass.data["select"].get_entity(audio)
    coordinator = hass.data["kodi_remote"][next(iter(hass.data["kodi_remote"]))]
    # Kodi refuses a stream that is not there: the list the entity saw was stale.
    coordinator.data.player.audio_streams = [Stream(index=99, language="eng")]
    with pytest.raises(HomeAssistantError):
        await entity.async_select_option("100. English")


def test_labels():
    assert audio_label(Stream(index=1, language="ara", codec="dtshd_ma", channels=6)) == (
        "2. Arabic DTS-HD MA 5.1"
    )
    assert audio_label(Stream(index=0)) == "1. Unknown"
    assert audio_label(Stream(index=0, language="xyz", codec="weird", channels=12)) == (
        "1. XYZ WEIRD 12ch"
    )
    assert audio_label(Stream(index=0, language="eng", channels=0)) == "1. English"
    assert subtitle_label(Stream(index=4, language="eng", name="English", forced=True)) == (
        "5. English (Forced)"
    )
    assert subtitle_label(Stream(index=0, language="eng", impaired=True)) == "1. English (SDH)"
    assert subtitle_label(Stream(index=0, name="Director", impaired=True)) == ("1. Director (SDH)")
    assert subtitle_label(Stream(index=0)) == "1. Unknown"


def test_duplicate_labels_stay_separate():
    streams = [Stream(index=0, language="eng"), Stream(index=0, language="eng")]
    assert label_map(streams, audio_label) == {"1. English": 0, "1. English (2)": 0}
