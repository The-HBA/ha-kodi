"""The player and the queues: what Kodi does for `Player.*` and `Playlist.*` calls."""

from __future__ import annotations

from typing import Any

from .core import (
    FULLSCREEN_VIDEO,
    HOME,
    Playing,
    failed,
    invalid_params,
    rpc,
    seconds_of,
    time_dict,
)
from .library import LibraryMixin
from .store import ALWAYS, copy, project

LIBRARY_KEYS = {
    "movieid": "movie",
    "episodeid": "episode",
    "musicvideoid": "musicvideo",
    "songid": "song",
}
SEEK_STEPS = {"smallforward": 30, "smallbackward": -30, "bigforward": 600, "bigbackward": -600}
CAN = {
    "canseek": True,
    "canchangespeed": True,
    "canmove": False,
    "canrepeat": True,
    "canrotate": False,
    "canshuffle": True,
    "canzoom": True,
    "live": False,
    "partymode": False,
}


def _cycle(current: int, count: int, step: str) -> int:
    return (current + (1 if step == "next" else -1)) % max(count, 1)


class PlayerMixin(LibraryMixin):
    """`Player.*` and `Playlist.*`."""

    # --- starting and stopping ---------------------------------------------------------

    def template(self, flavour: str) -> dict[str, Any]:
        """Streams and totals recorded for a film or for an add-on video."""
        merged: dict[str, Any] = {}
        for result in self.store.results("Player.GetProperties", f"playing-{flavour}"):
            merged.update(result)
        return merged

    def resolve(self, ref: dict[str, Any]) -> dict[str, Any]:
        """The item an `item` parameter points at, as Kodi would list it."""
        for field, kind in LIBRARY_KEYS.items():
            if field in ref:
                item = self.find_item(kind, ref[field])
                if not item:
                    raise failed()
                return item
        if "file" in ref:
            return self.item_of_file(ref["file"])
        raise failed()

    def item_of_file(self, file: str) -> dict[str, Any]:
        found = [i for r in self.store.results("Player.GetItem") for i in [r["item"]]]
        for kind in LIBRARY_KEYS.values():
            found += self.library_items(kind)
        for result in self.store.results("Files.GetDirectory"):
            found += result.get("files", [])
        item = next((i for i in found if i.get("file") == file), None)
        if item is None:
            return {"label": file.rsplit("/", 1)[-1], "file": file, "type": "unknown"}
        item = copy(item)
        item.setdefault("type", "unknown")
        if item["type"] == "unknown":
            item.pop("id", None)
        return item

    def begin(self, queue: int, position: int, *, resume: bool | None = None) -> None:
        """Play the item at a queue position."""
        if self.player:
            self.notify(
                "Player.OnStop", {"end": False, "item": self.player_data(self.player)["item"]}
            )
        item = self.playlists[queue][position]
        flavour = "film" if item.get("id") is not None else "addon"
        template = self.template(flavour)
        duration = float(item.get("runtime") or 0) or seconds_of(template.get("totaltime", {}))
        start = (item.get("resume") or {}).get("position", 0) if resume else 0
        subtitles = template.get("subtitles", [])
        player = Playing(
            id=queue,
            type="audio" if queue == 0 else "video",
            item=item,
            flavour=flavour,
            duration=duration or 0.0,
            position=float(start),
            since=self.now(),
            audiostreams=copy(template.get("audiostreams", [])),
            subtitles=copy(subtitles),
            videostreams=copy(template.get("videostreams", [])),
            audio=(template.get("currentaudiostream") or {}).get("index", 0),
            subtitle=(template.get("currentsubtitle") or {}).get("index"),
            queue_position=position,
        )
        self.player = player
        self.window = FULLSCREEN_VIDEO if queue == 1 else self.window
        data = self.player_data(player)
        self.notify("Player.OnPlay", data)
        self.notify("Player.OnAVStart", data)
        self.notify("Player.OnAVChange", data)

    def end(self) -> None:
        player = self.player
        if not player:
            return
        self.notify("Player.OnStop", {"end": False, "item": self.player_data(player)["item"]})
        self.player = None
        self.caching = False
        self.window = HOME

    def active(self, params: dict[str, Any]) -> Playing:
        player = self.player
        if not player or params.get("playerid") != player.id:
            raise failed()
        return player

    def items_of(self, ref: dict[str, Any]) -> list[dict[str, Any]]:
        """The items an `item` parameter stands for (a folder stands for all its files)."""
        if "directory" in ref:
            entry = self.store.with_param(
                "Files.GetDirectory", "directory", ref["directory"], self.states()
            )
            files = [
                f
                for f in ((entry and entry.result) or {}).get("files", [])
                if f["filetype"] == "file"
            ]
            if not files:
                raise failed()
            return [self.item_of_file(f["file"]) for f in files]
        return [self.resolve(ref)]

    @rpc("Player.Open")
    def player_open(self, params: dict[str, Any]) -> str:
        ref = params["item"]
        if "playlistid" in ref:
            queue = ref["playlistid"]
            position = ref.get("position", 0)
            if queue not in self.playlists or position >= len(self.playlists[queue]):
                raise failed()
        else:
            items = self.items_of(ref)
            queue = 0 if items[0].get("type") == "song" else 1
            self.playlists[queue] = items
            position = 0
        self.begin(queue, position, resume=(params.get("options") or {}).get("resume"))
        return "OK"

    @rpc("Player.Stop")
    def player_stop(self, params: dict[str, Any]) -> str:
        self.active(params)
        self.end()
        return "OK"

    # --- reading -----------------------------------------------------------------------

    def properties(self, player: Playing | None) -> dict[str, Any]:
        if player is None:
            empty = {"hours": 0, "milliseconds": 0, "minutes": 0, "seconds": 0}
            return {
                **dict.fromkeys(CAN, False),
                "speed": 0,
                "time": empty,
                "totaltime": empty,
                "percentage": 0.0,
                "audiostreams": [],
                "subtitles": [],
                "videostreams": [],
                "currentaudiostream": {},
                "currentsubtitle": {},
                "currentvideostream": {},
                "subtitleenabled": False,
                "position": -1,
                "repeat": "off",
                "shuffled": False,
                "cachepercentage": 0.0,
                "type": "video",
                "playlistid": 1,
            }
        here = self.position(player)
        current = [s for s in player.subtitles if s["index"] == player.subtitle]
        return {
            **CAN,
            "speed": player.speed,
            "time": time_dict(here),
            "totaltime": time_dict(player.duration),
            "percentage": 100 * here / player.duration if player.duration else 0.0,
            "audiostreams": copy(player.audiostreams),
            "currentaudiostream": copy(
                next((a for a in player.audiostreams if a["index"] == player.audio), {})
            ),
            "subtitles": copy(player.subtitles),
            "currentsubtitle": copy(current[0]) if current else {},
            "subtitleenabled": player.subtitle_on,
            "videostreams": copy(player.videostreams),
            "currentvideostream": copy((player.videostreams or [{}])[0]),
            "position": player.queue_position,
            "repeat": player.repeat,
            "shuffled": player.shuffled,
            "cachepercentage": 5.0 if self.caching else 100.0,
            "type": player.type,
            "playlistid": player.id,
        }

    @rpc("Player.GetActivePlayers")
    def active_players(self, _params: dict[str, Any]) -> list[dict[str, Any]]:
        player = self.player
        return (
            [{"playerid": player.id, "playertype": "internal", "type": player.type}]
            if player
            else []
        )

    @rpc("Player.GetProperties")
    def player_properties(self, params: dict[str, Any]) -> dict[str, Any]:
        player = self.player if self.player and self.player.id == params["playerid"] else None
        everything = self.properties(player)
        return {name: everything[name] for name in params["properties"] if name in everything}

    @rpc("Player.GetItem")
    def player_item(self, params: dict[str, Any]) -> dict[str, Any]:
        player = self.player if self.player and self.player.id == params["playerid"] else None
        if player is None:
            return {"item": {"label": "", "type": "unknown"}}
        return {"item": project(player.item, params.get("properties", []))}

    @rpc("Player.GetAudioDelay")
    def audio_delay(self, _params: dict[str, Any]) -> dict[str, float]:
        return {"offset": self.player.audio_delay if self.player else 0.0}

    @rpc("Player.GetViewMode")
    def view_mode(self, _params: dict[str, Any]) -> dict[str, Any]:
        if self.player:
            return copy(self.player.view_mode)
        return {
            "nonlinearstretch": False,
            "pixelratio": 1.0,
            "verticalshift": 0.0,
            "viewmode": "normal",
            "zoom": 1.0,
        }

    # --- transport ---------------------------------------------------------------------

    def change_speed(self, player: Playing, speed: int) -> None:
        was = player.speed
        self.set_speed(player, speed)
        data = self.player_data(player)
        if speed == 0:
            self.notify("Player.OnPause", data)
        elif was == 0:
            self.notify("Player.OnResume", data)
        else:
            self.notify("Player.OnSpeedChanged", data)

    @rpc("Player.PlayPause")
    def play_pause(self, params: dict[str, Any]) -> dict[str, int]:
        player = self.active(params)
        play = params.get("play", "toggle")
        playing = player.speed != 0 if play == "toggle" else not play
        self.change_speed(player, 0 if playing else 1)
        return {"speed": player.speed}

    @rpc("Player.SetSpeed")
    def set_player_speed(self, params: dict[str, Any]) -> dict[str, int]:
        player = self.active(params)
        speed = params["speed"]
        if isinstance(speed, str):
            speed = player.speed + (1 if speed == "increment" else -1)
        self.change_speed(player, speed)
        return {"speed": player.speed}

    @rpc("Player.Seek")
    def seek(self, params: dict[str, Any]) -> dict[str, Any]:
        player = self.active(params)
        value = params["value"]
        if "percentage" in value:
            target = player.duration * value["percentage"] / 100
        elif "time" in value:
            target = seconds_of(value["time"])
        elif "seconds" in value:
            target = self.position(player) + value["seconds"]
        else:
            target = self.position(player) + SEEK_STEPS[value["step"]]
        self.set_position(player, target)
        here = self.position(player)
        data = self.player_data(player)
        data["player"].update({"time": time_dict(here), "seekoffset": time_dict(0)})
        self.notify("Player.OnSeek", data)
        return {
            "percentage": 100 * here / player.duration if player.duration else 0.0,
            "time": time_dict(here),
            "totaltime": time_dict(player.duration),
        }

    @rpc("Player.GoTo")
    def go_to(self, params: dict[str, Any]) -> str:
        player = self.active(params)
        queue = self.playlists[player.id]
        target = params["to"]
        if isinstance(target, str):
            target = player.queue_position + (1 if target == "next" else -1)
        if 0 <= target < len(queue):
            self.begin(player.id, target)
        return "OK"

    # --- streams -----------------------------------------------------------------------

    @rpc("Player.SetAudioStream")
    def set_audio(self, params: dict[str, Any]) -> str:
        player = self.active(params)
        stream = params["stream"]
        indexes = [a["index"] for a in player.audiostreams]
        if isinstance(stream, str):
            stream = indexes[_cycle(indexes.index(player.audio), len(indexes), stream)]
        if stream not in indexes:
            raise invalid_params()
        player.audio = stream
        self.notify("Player.OnAVChange", self.player_data(player))
        return "OK"

    @rpc("Player.SetSubtitle")
    def set_subtitle(self, params: dict[str, Any]) -> str:
        player = self.active(params)
        choice = params["subtitle"]
        indexes = [s["index"] for s in player.subtitles]
        if choice == "off":
            player.subtitle_on = False
        elif choice == "on":
            player.subtitle_on = True
        else:
            if isinstance(choice, str):
                here = indexes.index(player.subtitle) if player.subtitle in indexes else -1
                choice = indexes[_cycle(here, len(indexes), choice)]
            if choice not in indexes:
                raise invalid_params()
            player.subtitle = choice
            if params.get("enable") is not None:
                player.subtitle_on = bool(params["enable"])
        self.notify("Player.OnAVChange", self.player_data(player))
        return "OK"

    @rpc("Player.AddSubtitle")
    def add_subtitle(self, params: dict[str, Any]) -> str:
        player = self.active(params)
        name = params["subtitle"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
        index = max((s["index"] for s in player.subtitles), default=-1) + 1
        player.subtitles.append(
            {
                "index": index,
                "isdefault": False,
                "isforced": False,
                "isimpaired": False,
                "language": "und",
                "name": f"{name} (External)",
            }
        )
        player.subtitle, player.subtitle_on = index, True
        self.notify("Player.OnAVChange", self.player_data(player))
        return "OK"

    @rpc("Player.SetRepeat")
    def set_repeat(self, params: dict[str, Any]) -> str:
        player = self.active(params)
        mode = params["repeat"]
        if mode == "cycle":
            order = ["off", "one", "all"]
            mode = order[(order.index(player.repeat) + 1) % 3]
        player.repeat = mode
        return "OK"

    @rpc("Player.SetShuffle")
    def set_shuffle(self, params: dict[str, Any]) -> str:
        player = self.active(params)
        shuffle = params["shuffle"]
        player.shuffled = (not player.shuffled) if shuffle == "toggle" else shuffle
        return "OK"

    @rpc("Player.SetAudioDelay")
    def set_audio_delay(self, params: dict[str, Any]) -> str:
        player = self.active(params)
        offset = params["offset"]
        if isinstance(offset, str):
            offset = player.audio_delay + (0.025 if offset == "increment" else -0.025)
        player.audio_delay = round(offset, 3)
        return "OK"

    @rpc("Player.SetViewMode")
    def set_view_mode(self, params: dict[str, Any]) -> str:
        if not self.player:
            raise failed()
        mode = params["viewmode"]
        self.player.view_mode = (
            {**self.player.view_mode, **mode}
            if isinstance(mode, dict)
            else {**self.player.view_mode, "viewmode": mode}
        )
        return "OK"

    # --- queues ------------------------------------------------------------------------

    def queue_of(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        queue = self.playlists.get(params["playlistid"])
        if queue is None:
            raise invalid_params()
        return queue

    @rpc("Playlist.GetItems")
    def playlist_items(self, params: dict[str, Any]) -> dict[str, Any]:
        queue = self.queue_of(params)
        limits = params.get("limits") or {}
        start, end = limits.get("start", 0), min(limits.get("end", len(queue)), len(queue))
        items = [project(i, params.get("properties", [])) for i in queue[start:end]]
        for item in items:
            item.setdefault("title", item.get("label", ""))
        result: dict[str, Any] = {
            "limits": {"start": start, "end": max(end, start), "total": len(queue)}
        }
        if items:
            result["items"] = items
        return result

    @rpc("Playlist.GetPlaylists")
    def playlists_list(self, _params: dict[str, Any]) -> list[dict[str, str]]:
        return [
            {"playlistid": 0, "type": "audio"},
            {"playlistid": 1, "type": "video"},
            {"playlistid": 2, "type": "picture"},
        ]

    @rpc("Playlist.Add", "Playlist.Insert")
    def playlist_add(self, params: dict[str, Any]) -> str:
        queue = self.queue_of(params)
        items = self.items_of(params["item"])
        position = params.get("position", len(queue))
        queue[position:position] = items
        player = self.player
        if player and player.id == params["playlistid"] and position <= player.queue_position:
            player.queue_position += len(items)
        return "OK"

    @rpc("Playlist.Remove")
    def playlist_remove(self, params: dict[str, Any]) -> str:
        queue = self.queue_of(params)
        position = params["position"]
        if not 0 <= position < len(queue):
            raise invalid_params()
        del queue[position]
        player = self.player
        if player and player.id == params["playlistid"] and position < player.queue_position:
            player.queue_position -= 1
        return "OK"

    @rpc("Playlist.Clear")
    def playlist_clear(self, params: dict[str, Any]) -> str:
        self.queue_of(params).clear()
        return "OK"

    @rpc("Playlist.Swap")
    def playlist_swap(self, params: dict[str, Any]) -> str:
        queue = self.queue_of(params)
        a, b = params["position1"], params["position2"]
        if not (0 <= a < len(queue) and 0 <= b < len(queue)):
            raise invalid_params()
        queue[a], queue[b] = queue[b], queue[a]
        return "OK"


__all__ = ["ALWAYS", "PlayerMixin"]
