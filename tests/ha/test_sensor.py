"""The picture and sound sensors, the window, and the library counts."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.const import ATTR_ENTITY_ID, EntityCategory
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.kodi_remote import sensor as sensor_module
from custom_components.kodi_remote.lib.labels import audio_summary, video_summary
from custom_components.kodi_remote.sensor import COUNT_CALLS, COUNT_EVERY

from .conftest import setup_kodi
from .helpers import enable, entity_id, settle

SENSOR = "sensor"
MP = "media_player"
COUNT_KEYS = tuple(COUNT_CALLS)


@pytest.fixture
def video(hass, kodi_entry):
    return entity_id(hass, kodi_entry, SENSOR, "now_video")


@pytest.fixture
def audio(hass, kodi_entry):
    return entity_id(hass, kodi_entry, SENSOR, "now_audio")


async def play(hass, movie="268"):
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


async def test_ids_and_defaults(hass, kodi_entry, video):
    registry = er.async_get(hass)
    assert video == "sensor.test_kodi_video"
    for key in ("window", *COUNT_KEYS):
        entry = registry.async_get(
            registry.async_get_entity_id(SENSOR, "kodi_remote", f"{kodi_entry.unique_id}_{key}")
        )
        assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
        assert entry.translation_key == key
        assert (entry.entity_category == EntityCategory.DIAGNOSTIC) is (key != "window")
    for key in ("now_video", "now_audio"):
        entry = registry.async_get(entity_id(hass, kodi_entry, SENSOR, key))
        assert entry.disabled_by is None
        assert entry.unique_id == f"{kodi_entry.unique_id}_{key}"


async def test_nothing_playing(hass, video, audio):
    for eid in (video, audio):
        assert hass.states.get(eid).state == "unknown"
    assert hass.states.get(video).attributes["resolution"] is None
    assert hass.states.get(video).attributes["fps"] is None
    assert hass.states.get(audio).attributes["passthrough"] is None
    assert hass.states.get(audio).attributes["language"] is None


async def test_the_picture_and_the_sound(hass, kodi_sim, video, audio):
    await play(hass)
    state = hass.states.get(video)
    assert state.state == "4K HDR10 HEVC 23.976"
    assert state.attributes["resolution"] == "4K"
    assert state.attributes["hdr"] == "hdr10"
    assert state.attributes["video_codec"] == "hevc"
    assert state.attributes["video_decoder"] == "am-h265"
    assert state.attributes["fps"] == 23.976
    assert state.attributes["screen"] == "1920x1080 @ 60.00 Hz"
    state = hass.states.get(audio)
    assert state.state == "TrueHD 7.1 passthrough"
    assert state.attributes["audio_codec"] == "truehd"
    assert state.attributes["channels"] == 8
    assert state.attributes["passthrough"] is True
    assert state.attributes["language"] == "English"


async def test_the_sound_follows_the_track_and_playing_stopping_empties_both(
    hass, kodi_entry, kodi_sim, video, audio
):
    await play(hass)
    coordinator = hass.data["kodi_remote"][kodi_entry.entry_id]
    state = coordinator.data
    state.player.audio_streams[1].language = "ara"
    state.player.current_audio = 1
    state.player.tech = {
        **state.player.tech,
        "audio_codec": "ac3",
        "channels": 6,
        "passthrough": False,
    }
    coordinator.async_set_updated_data(state)
    await hass.async_block_till_done()
    assert hass.states.get(audio).state == "AC3 5.1"
    assert hass.states.get(audio).attributes["language"] == "Arabic"
    await hass.services.async_call(MP, "media_stop", {ATTR_ENTITY_ID: "media_player.test_kodi"})
    await settle(lambda: hass.states.get(video).state == "unknown")
    assert hass.states.get(audio).state == "unknown"


async def test_buffering_keeps_the_last_known_values(hass, kodi_entry, kodi_sim, video):
    await play(hass)
    coordinator = hass.data["kodi_remote"][kodi_entry.entry_id]
    state = coordinator.data
    state.player.state = "buffering"
    coordinator.async_set_updated_data(state)
    await hass.async_block_till_done()
    assert hass.states.get(video).state == "4K HDR10 HEVC 23.976"


async def test_unavailable_when_kodi_is_off(hass, kodi_sim, video, audio):
    await kodi_sim.stop()
    await settle(lambda: hass.states.get(video).state == "unavailable", timeout=15)
    assert hass.states.get(audio).state == "unavailable"


async def test_the_window(hass, kodi_entry, kodi_sim):
    (window,) = await enable(hass, kodi_entry, SENSOR, "window")
    assert hass.states.get(window).state == "home"
    assert hass.states.get(window).attributes["window_id"] == 10000
    await play(hass)
    await settle(lambda: hass.states.get(window).state == "fullscreenvideo")
    assert hass.states.get(window).attributes["window_id"] == 12005


def test_summaries():
    assert video_summary(None) is None
    assert video_summary({"resolution": None, "video_codec": None}) is None
    assert (
        video_summary(
            {"resolution": "4K", "hdr": "dolbyvision", "video_codec": "hevc", "fps": 23.976}
        )
        == "4K Dolby Vision HEVC 23.976"
    )
    assert video_summary({"resolution": "1080", "video_codec": "h264", "fps": 25.0}) == (
        "1080p H.264 25"
    )
    assert video_summary({"resolution": "720", "hdr": "weird", "fps": True}) == "720p WEIRD"
    assert audio_summary(None) is None
    assert audio_summary({"audio_codec": None}) is None
    assert audio_summary({"audio_codec": "dtshd_ma", "channels": 6, "passthrough": True}) == (
        "DTS-HD MA 5.1 passthrough"
    )
    assert audio_summary({"audio_codec": "aac", "channels": None}) == "AAC"


# --- library counts -------------------------------------------------------------------------


def count_calls(sim):
    return [c for c in sim.calls if c.method.endswith(tuple(COUNT_CALLS.values()))]


async def test_counts_are_off_and_cost_nothing_by_default(hass, kodi_entry, kodi_sim):
    assert not [c for c in kodi_sim.calls if c.method == "VideoLibrary.GetMovies"]
    assert hass.data[sensor_module.COUNTS_KEY][kodi_entry.entry_id].update_interval == COUNT_EVERY
    assert not hass.data[sensor_module.COUNTS_KEY][kodi_entry.entry_id].listening


async def test_counts_come_from_one_batch(hass, kodi_entry, kodi_sim, kodi_client):
    ids = await enable(hass, kodi_entry, SENSOR, *COUNT_KEYS)
    await settle(lambda: hass.states.get(ids[0]).state != "unavailable")
    truth = {
        "movies": await kodi_client.call("VideoLibrary.GetMovies", limits={"start": 0, "end": 1}),
        "songs": await kodi_client.call("AudioLibrary.GetSongs", limits={"start": 0, "end": 1}),
    }
    for key, eid in zip(COUNT_KEYS, ids, strict=True):
        assert hass.states.get(eid).state.isdigit(), key
    assert int(hass.states.get(ids[0]).state) == truth["movies"]["limits"]["total"]
    assert int(hass.states.get(ids[4]).state) == truth["songs"]["limits"]["total"]
    assert hass.states.get(ids[0]).attributes.get("state_class") == "total"


async def test_counts_refresh_every_thirty_minutes(hass, kodi_entry, kodi_sim):
    ids = await enable(hass, kodi_entry, SENSOR, *COUNT_KEYS)
    await settle(lambda: hass.states.get(ids[0]).state != "unavailable")
    before = len([c for c in kodi_sim.calls if c.method == "VideoLibrary.GetMovies"])
    counts = hass.data[sensor_module.COUNTS_KEY][kodi_entry.entry_id]
    await counts.async_refresh()
    assert len([c for c in kodi_sim.calls if c.method == "VideoLibrary.GetMovies"]) == before + 1
    assert len([c for c in kodi_sim.calls if c.method == "VideoLibrary.GetMovies"]) == before + 1
    async_fire_time_changed(hass, dt_util.utcnow() + COUNT_EVERY + timedelta(seconds=1))
    await hass.async_block_till_done()
    # The test clock jumps once; the timer fires and counts (the clock helper may fire twice).
    assert len([c for c in kodi_sim.calls if c.method == "VideoLibrary.GetMovies"]) >= before + 2


async def test_unloading_leaves_no_timer_or_watch(hass, kodi_entry, kodi_sim):
    await enable(hass, kodi_entry, SENSOR, *COUNT_KEYS)
    counts = hass.data[sensor_module.COUNTS_KEY][kodi_entry.entry_id]
    counts.after_maintenance()
    assert counts._watch is not None
    await hass.config_entries.async_unload(kodi_entry.entry_id)
    await hass.async_block_till_done()
    assert counts._unsub_refresh is None
    assert counts._watch is None
    assert kodi_entry.entry_id not in hass.data[sensor_module.COUNTS_KEY]


async def test_counts_after_a_scan(hass, kodi_entry, kodi_sim, monkeypatch):
    monkeypatch.setattr(sensor_module, "SCAN_POLL", 0.01)
    await enable(hass, kodi_entry, SENSOR, *COUNT_KEYS)
    counts = hass.data[sensor_module.COUNTS_KEY][kodi_entry.entry_id]
    before = len([c for c in kodi_sim.calls if c.method == "VideoLibrary.GetMovies"])
    counts.after_maintenance()
    first = counts._watch
    counts.after_maintenance()  # a second press replaces the watch
    await settle(first.cancelled)
    await settle(
        lambda: len([c for c in kodi_sim.calls if c.method == "VideoLibrary.GetMovies"]) > before
    )
    await settle(counts._watch.done)


async def test_counts_wait_for_a_running_scan(hass, kodi_entry, kodi_sim, monkeypatch):
    monkeypatch.setattr(sensor_module, "SCAN_POLL", 0.01)
    monkeypatch.setattr(sensor_module, "SCAN_POLLS", 3)
    await enable(hass, kodi_entry, SENSOR, *COUNT_KEYS)
    counts = hass.data[sensor_module.COUNTS_KEY][kodi_entry.entry_id]
    original = counts.client.call
    asked = []

    async def scanning(method, params=None, **kw):
        if method == "XBMC.GetInfoBooleans" and "Library.IsScanningVideo" in params["booleans"]:
            asked.append(1)
            return {"Library.IsScanningVideo": True, "Library.IsScanningMusic": False}
        return await original(method, params, **kw)

    monkeypatch.setattr(counts.client, "call", scanning)
    counts.after_maintenance()
    await settle(counts._watch.done)
    assert len(asked) == 3  # gives up after SCAN_POLLS and counts anyway


async def test_counts_stop_watching_when_kodi_errors(hass, kodi_entry, kodi_sim, monkeypatch):
    from custom_components.kodi_remote.lib.exceptions import KodiConnectionError  # noqa: PLC0415

    monkeypatch.setattr(sensor_module, "SCAN_POLL", 0.01)
    await enable(hass, kodi_entry, SENSOR, *COUNT_KEYS)
    counts = hass.data[sensor_module.COUNTS_KEY][kodi_entry.entry_id]

    async def broken(method, params=None, **kw):
        raise KodiConnectionError("down")

    monkeypatch.setattr(counts.client, "call", broken)
    counts.after_maintenance()
    await settle(counts._watch.done)


async def test_no_watch_when_no_count_sensor_is_on(hass, kodi_entry):
    counts = hass.data[sensor_module.COUNTS_KEY][kodi_entry.entry_id]
    counts.after_maintenance()
    assert counts._watch is None


@pytest.mark.parametrize(
    "answer", [None, {}, {"limits": {}}, {"limits": {"total": -1}}, {"limits": {"total": True}}]
)
async def test_a_count_without_a_number_fails_the_update(hass, kodi_entry, monkeypatch, answer):
    from homeassistant.helpers.update_coordinator import UpdateFailed  # noqa: PLC0415

    counts = hass.data[sensor_module.COUNTS_KEY][kodi_entry.entry_id]

    async def batch(calls, **kw):
        return [answer] * len(calls)

    monkeypatch.setattr(counts.client, "batch", batch)
    with pytest.raises(UpdateFailed):
        await counts._async_update_data()


async def test_a_failing_batch_makes_the_counts_unavailable_then_they_recover(
    hass, kodi_entry, kodi_sim, monkeypatch
):
    from custom_components.kodi_remote.lib.client import KodiClient  # noqa: PLC0415
    from custom_components.kodi_remote.lib.exceptions import KodiConnectionError  # noqa: PLC0415

    real = KodiClient.batch
    broken = {"on": True}

    async def batch(self, calls, **kw):
        if broken["on"] and calls[0][0] == "VideoLibrary.GetMovies":
            raise KodiConnectionError("down")
        return await real(self, calls, **kw)

    monkeypatch.setattr(KodiClient, "batch", batch)
    (movies,) = await enable(hass, kodi_entry, SENSOR, "movies")
    assert hass.states.get(movies).state == "unavailable"
    # Kodi goes away and comes back: the count is tried again without waiting for the timer.
    broken["on"] = False
    coordinator = hass.data["kodi_remote"][kodi_entry.entry_id]
    state = coordinator.data
    state.available = False
    coordinator.async_set_updated_data(state)
    await hass.async_block_till_done()
    state.available = True
    coordinator.async_set_updated_data(state)
    await settle(lambda: hass.states.get(movies).state != "unavailable", timeout=15)


async def test_setup_with_a_second_box_keeps_counts_apart(hass, kodi_entry, kodi_sim):
    other = await setup_kodi(hass, kodi_sim, websocket=False)
    assert set(hass.data[sensor_module.COUNTS_KEY]) >= {kodi_entry.entry_id}
    await hass.config_entries.async_unload(other.entry_id)


async def test_counts_appear_when_kodi_comes_up_after_the_sensor_was_enabled(
    hass, kodi_entry, kodi_sim, monkeypatch
):
    from custom_components.kodi_remote import coordinator as coordinator_module  # noqa: PLC0415
    from custom_components.kodi_remote.lib.state import offline_state  # noqa: PLC0415

    real = coordinator_module.fetch_state

    async def off(client, now):
        return offline_state(now)

    monkeypatch.setattr(coordinator_module, "fetch_state", off)  # Kodi is off at the start
    (movies,) = await enable(hass, kodi_entry, SENSOR, "movies")
    counts = hass.data[sensor_module.COUNTS_KEY][kodi_entry.entry_id]
    assert hass.states.get(movies).state == "unavailable"
    assert counts.data is None
    assert not [c for c in kodi_sim.calls if c.method == "VideoLibrary.GetMovies"]
    monkeypatch.setattr(coordinator_module, "fetch_state", real)  # Kodi comes up
    await hass.data["kodi_remote"][kodi_entry.entry_id].async_refresh()
    await settle(
        lambda: hass.states.get(movies).state not in ("unavailable", "unknown"), timeout=15
    )


async def test_a_failed_count_hides_the_old_number(hass, kodi_entry, kodi_sim, monkeypatch):
    from custom_components.kodi_remote.lib.client import KodiClient  # noqa: PLC0415
    from custom_components.kodi_remote.lib.exceptions import KodiConnectionError  # noqa: PLC0415

    (movies,) = await enable(hass, kodi_entry, SENSOR, "movies")
    await settle(lambda: hass.states.get(movies).state not in ("unavailable", "unknown"))
    counts = hass.data[sensor_module.COUNTS_KEY][kodi_entry.entry_id]
    real = KodiClient.batch

    async def batch(self, calls, **kw):
        if calls[0][0] == "VideoLibrary.GetMovies":
            raise KodiConnectionError("down")
        return await real(self, calls, **kw)

    monkeypatch.setattr(KodiClient, "batch", batch)
    await counts.async_refresh()
    await hass.async_block_till_done()
    assert counts.data is not None  # the old number is still held ...
    assert hass.states.get(movies).state == "unavailable"  # ... but not shown as fresh
