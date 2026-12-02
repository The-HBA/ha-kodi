"""Sensors: what plays (picture and sound), Kodi's window, and the library counts."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
from typing import TYPE_CHECKING, Any, Final

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN
from .entity import KodiEntity
from .lib.exceptions import KodiError
from .lib.labels import audio_summary, language_name, video_summary

if TYPE_CHECKING:
    from collections.abc import Callable

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from . import KodiConfigEntry
    from .coordinator import KodiCoordinator
    from .lib.client import KodiClient

_LOGGER = logging.getLogger(__name__)

PARALLEL_UPDATES = 0

COUNTS_KEY: Final = f"{DOMAIN}_counts"
COUNT_EVERY: Final = timedelta(minutes=30)
#: The one batch that reads every count: key -> (method, the count is `limits.total`).
COUNT_CALLS: Final = {
    "movies": "VideoLibrary.GetMovies",
    "tv_shows": "VideoLibrary.GetTVShows",
    "episodes": "VideoLibrary.GetEpisodes",
    "albums": "AudioLibrary.GetAlbums",
    "songs": "AudioLibrary.GetSongs",
}
ONE_ROW: Final = {"limits": {"start": 0, "end": 1}}
#: After a scan or clean: look this often (seconds), this many times, then count anyway.
SCAN_POLL: Final = 5.0
SCAN_POLLS: Final = 360
SCANNING: Final = ("Library.IsScanningVideo", "Library.IsScanningMusic")


class KodiCounts(DataUpdateCoordinator[dict[str, int]]):
    """The library counts of one box: one batched call, every 30 minutes and after a scan.

    It runs only while a count sensor is enabled (no listener, no timer).
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: KodiClient) -> None:
        """Create the coordinator; it does nothing until a sensor listens."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} counts {entry.title}",
            update_interval=COUNT_EVERY,
            always_update=False,
        )
        self.client = client
        self._watch: asyncio.Task[None] | None = None

    @property
    def listening(self) -> bool:
        """Whether any count sensor is enabled."""
        return bool(self._listeners)

    async def _async_update_data(self) -> dict[str, int]:
        try:
            answers = await self.client.batch([(m, ONE_ROW) for m in COUNT_CALLS.values()])
        except KodiError as err:
            raise UpdateFailed(str(err)) from err
        counts: dict[str, int] = {}
        for key, answer in zip(COUNT_CALLS, answers, strict=True):
            total = ((answer or {}).get("limits") or {}).get("total") if answer else None
            if not isinstance(total, int) or isinstance(total, bool) or total < 0:
                raise UpdateFailed(f"{COUNT_CALLS[key]} gave no count")
            counts[key] = total
        return counts

    def after_maintenance(self) -> None:
        """Count again once Kodi has finished the scan or clean that was just started."""
        if not self.listening:
            return
        if self._watch is not None:
            self._watch.cancel()
        self._watch = self.config_entry.async_create_background_task(
            self.hass, self._count_when_done(), f"{DOMAIN} count after scan"
        )

    async def _count_when_done(self) -> None:
        for _ in range(SCAN_POLLS):
            await asyncio.sleep(SCAN_POLL)
            try:
                answer = await self.client.call(
                    "XBMC.GetInfoBooleans", {"booleans": list(SCANNING)}
                )
            except KodiError:
                break
            if not isinstance(answer, dict) or not any(answer.get(k) is True for k in SCANNING):
                break
        await self.async_refresh()

    async def async_shutdown(self) -> None:
        """Stop the timer and the watch."""
        if self._watch is not None:
            self._watch.cancel()
            self._watch = None
        await super().async_shutdown()


def counts_of(hass: HomeAssistant, entry: ConfigEntry) -> KodiCounts:
    """Return the counts of a box; made on first use, shut down when the entry unloads."""
    found: dict[str, KodiCounts] = hass.data.setdefault(COUNTS_KEY, {})
    if (counts := found.get(entry.entry_id)) is None:
        counts = found[entry.entry_id] = KodiCounts(
            hass, entry, hass.data[DOMAIN][entry.entry_id].client
        )

        async def stop() -> None:
            found.pop(entry.entry_id, None)
            await counts.async_shutdown()

        entry.async_on_unload(stop)
    return counts


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KodiConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors of one box."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    counts = counts_of(hass, entry)
    async_add_entities(
        [
            KodiNowVideo(coordinator, entry),
            KodiNowAudio(coordinator, entry),
            KodiWindow(coordinator, entry),
            *(KodiCount(coordinator, entry, counts, key) for key in COUNT_CALLS),
        ]
    )


class KodiSensor(KodiEntity, SensorEntity):
    """A sensor that is unavailable while Kodi cannot be reached."""

    @property
    def available(self) -> bool:
        """Whether Kodi answers."""
        return super().available and self.coordinator.data.available

    @property
    def _tech(self) -> dict[str, Any] | None:
        player = self.coordinator.data.player
        return player.tech if player.state not in ("off", "idle") else None


class KodiNowVideo(KodiSensor):
    """The picture Kodi plays: `4K Dolby Vision HEVC 23.976`."""

    def __init__(self, coordinator: KodiCoordinator, entry: ConfigEntry) -> None:
        """Create the sensor."""
        super().__init__(coordinator, entry, "now_video")

    @property
    def native_value(self) -> str | None:
        """The summary; None when nothing plays."""
        return video_summary(self._tech)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The parts of the summary, and the screen."""
        tech = self._tech if self.native_value is not None else None
        tech = tech or {}
        return {
            key: tech.get(key)
            for key in ("resolution", "hdr", "video_codec", "video_decoder", "fps", "screen")
        }


class KodiNowAudio(KodiSensor):
    """The sound Kodi plays: `DTS-HD MA 5.1 passthrough`."""

    def __init__(self, coordinator: KodiCoordinator, entry: ConfigEntry) -> None:
        """Create the sensor."""
        super().__init__(coordinator, entry, "now_audio")

    @property
    def native_value(self) -> str | None:
        """The summary; None when nothing plays."""
        return audio_summary(self._tech)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The parts of the summary, and the language of the current track."""
        tech = self._tech if self.native_value is not None else None
        tech = tech or {}
        player = self.coordinator.data.player
        current = next((s for s in player.audio_streams if s.index == player.current_audio), None)
        return {
            "audio_codec": tech.get("audio_codec"),
            "channels": tech.get("channels"),
            "passthrough": tech.get("passthrough") if tech else None,
            "language": language_name(current.language) if current and tech else None,
        }


class KodiWindow(KodiSensor):
    """The window Kodi shows."""

    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: KodiCoordinator, entry: ConfigEntry) -> None:
        """Create the sensor."""
        super().__init__(coordinator, entry, "window")

    @property
    def native_value(self) -> str | None:
        """Kodi's window name (`home`, `fullscreenvideo`, ...)."""
        window = self.coordinator.data.window
        return (window or {}).get("name") or None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Kodi's number for the window."""
        return {"window_id": (self.coordinator.data.window or {}).get("id")}


class KodiCount(KodiSensor):
    """How many movies, shows, episodes, albums or songs Kodi's library holds."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_state_class = SensorStateClass.TOTAL

    def __init__(
        self, coordinator: KodiCoordinator, entry: ConfigEntry, counts: KodiCounts, key: str
    ) -> None:
        """Create the sensor."""
        super().__init__(coordinator, entry, key)
        self._counts = counts
        self._key = key
        self._was_up = True

    async def async_added_to_hass(self) -> None:
        """Listen to the counts; the first one is read now."""
        await super().async_added_to_hass()
        remove: Callable[[], None] = self._counts.async_add_listener(self.async_write_ha_state)
        self.async_on_remove(remove)
        self._was_up = self.coordinator.data.available
        if self._counts.data is None and self.coordinator.data.available:
            self.entry.async_create_background_task(
                self.hass, self._counts.async_request_refresh(), f"{DOMAIN} first count"
            )

    def _handle_coordinator_update(self) -> None:
        # Kodi came back after a count failed: try again without waiting for the timer.
        was_up, self._was_up = self._was_up, self.coordinator.data.available
        failed = not self._counts.last_update_success or self._counts.data is None
        if self._was_up and not was_up and failed:
            self.entry.async_create_background_task(
                self.hass, self._counts.async_request_refresh(), f"{DOMAIN} count retry"
            )
        super()._handle_coordinator_update()

    @property
    def available(self) -> bool:
        """Whether Kodi answers and the last count worked."""
        return (
            super().available and self._counts.last_update_success and self._counts.data is not None
        )

    @property
    def native_value(self) -> int | None:
        """The count."""
        return (self._counts.data or {}).get(self._key)
