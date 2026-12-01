"""Windows, info labels, input, volume and settings."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from .core import FULLSCREEN_VIDEO, HOME, KEYBOARD_WINDOW, WINDOWS, invalid_params, rpc
from .player import PlayerMixin


def _clock(seconds: float) -> str:
    minutes, secs = divmod(round(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


class InfoMixin(PlayerMixin):
    """What the screen and the info system say, plus input, volume and settings."""

    def merged(self, method: str, state: str) -> dict[str, Any]:
        """All recorded answers of one method in one state, as one dictionary."""
        merged: dict[str, Any] = {}
        for result in self.store.results(method, state):
            merged.update(result)
        return merged

    # --- windows -----------------------------------------------------------------------

    @rpc("GUI.GetProperties")
    def gui_properties(self, params: dict[str, Any]) -> dict[str, Any]:
        idle = self.merged("GUI.GetProperties", "idle")
        if self.keyboard:
            control = ""
        else:
            control = "" if self.player else (idle.get("currentcontrol") or {}).get("label", "")
        everything = {
            **idle,
            "currentwindow": {"id": self.window[0], "label": self.window[1]},
            "currentcontrol": {"label": control},
            "fullscreen": self.window == FULLSCREEN_VIDEO,
        }
        return {name: everything[name] for name in params["properties"] if name in everything}

    @rpc("GUI.ActivateWindow")
    def activate_window(self, params: dict[str, Any]) -> str:
        window = params["window"]
        known = WINDOWS.get(str(window).lower()) or next(
            (w for w in WINDOWS.values() if w[0] == window), None
        )
        if known:
            self.window = known
        return "OK"

    @rpc("GUI.SetFullscreen")
    def set_fullscreen(self, params: dict[str, Any]) -> bool:
        if self.player:
            wanted = params["fullscreen"]
            on = self.window != FULLSCREEN_VIDEO if wanted == "toggle" else wanted
            self.window = FULLSCREEN_VIDEO if on else HOME
        return self.window == FULLSCREEN_VIDEO

    # --- info labels -------------------------------------------------------------------

    def label(self, name: str) -> str:
        player = self.player
        if name == "Control.GetLabel(311)":
            return self.keyboard.title if self.keyboard else ""
        if name == "Control.GetLabel(312)":
            return self.keyboard.value if self.keyboard else ""
        if name == "System.CurrentWindow":
            return self.window[1]
        if name == "System.CurrentControl":
            return "" if self.keyboard else ""
        if name.startswith(("VideoPlayer.", "Player.", "MusicPlayer.")):
            return self.player_label(name, player) if player else self.stale_label(name)
        return str(self.merged("XBMC.GetInfoLabels", "idle").get(name, ""))

    def stale_label(self, name: str) -> str:
        """Kodi keeps the last item's values in these labels after it stops."""
        last = self.last_player
        if last is None or name == "Player.TimeRemaining":
            return ""
        if name == "Player.FinishTime" or name.startswith("Player.Process("):
            return str(self.merged("XBMC.GetInfoLabels", "idle").get(name, ""))
        return self.player_label(name, last)

    def player_label(self, name: str, player: Any) -> str:
        left = max(player.duration - self.position(player), 0)
        item = player.item
        known = {
            "Player.TimeRemaining": _clock(left),
            "Player.FinishTime": (datetime.now(UTC) + timedelta(seconds=left)).strftime(
                "%-I:%M %p"
            ),
            "VideoPlayer.Title": item.get("label", ""),
            "Player.Title": item.get("label", ""),
            "VideoPlayer.TVShowTitle": item.get("showtitle", ""),
            "Player.Filename": str(item.get("file", "")).rsplit("/", 1)[-1],
            "Player.Filenameandpath": item.get("file", ""),
        }
        if name in known:
            return str(known[name])
        return str(self.merged("XBMC.GetInfoLabels", f"playing-{player.flavour}").get(name, ""))

    @rpc("XBMC.GetInfoLabels")
    def info_labels(self, params: dict[str, Any]) -> dict[str, str]:
        return {name: self.label(name) for name in params["labels"]}

    @rpc("XBMC.GetInfoBooleans")
    def info_booleans(self, params: dict[str, Any]) -> dict[str, bool]:
        player = self.player
        live = {
            "Player.Caching": self.caching,
            "Player.HasMedia": player is not None or self.starting is not None,
            "Player.Playing": bool(player and player.speed != 0),
            "Player.Paused": bool(player and player.speed == 0),
            "Window.IsActive(virtualkeyboard)": self.keyboard is not None,
            "Window.IsVisible(10103)": self.window == KEYBOARD_WINDOW,
            "Window.IsActive(fullscreenvideo)": self.window == FULLSCREEN_VIDEO,
        }
        recorded: dict[str, bool] = {}
        for result in self.store.results("XBMC.GetInfoBooleans", "idle"):
            recorded.update(result)
        return {name: live.get(name, recorded.get(name, False)) for name in params["booleans"]}

    # --- application -------------------------------------------------------------------

    @rpc("Application.GetProperties")
    def application_properties(self, params: dict[str, Any]) -> dict[str, Any]:
        everything = {
            **self.merged("Application.GetProperties", "idle"),
            "volume": self.volume,
            "muted": self.muted,
        }
        return {name: everything[name] for name in params["properties"] if name in everything}

    def volume_changed(self) -> None:
        self.notify("Application.OnVolumeChanged", {"muted": self.muted, "volume": self.volume})

    @rpc("Application.SetVolume")
    def set_volume(self, params: dict[str, Any]) -> int:
        volume = params["volume"]
        if isinstance(volume, str):
            volume = self.volume + (1 if volume == "increment" else -1)
        self.volume = min(max(volume, 0), 100)
        self.volume_changed()
        return self.volume

    @rpc("Application.SetMute")
    def set_mute(self, params: dict[str, Any]) -> bool:
        mute = params["mute"]
        self.muted = (not self.muted) if mute == "toggle" else mute
        self.volume_changed()
        return self.muted

    # --- input -------------------------------------------------------------------------

    @rpc("Input.Back")
    def input_back(self, _params: dict[str, Any]) -> str:
        self.close_keyboard()
        return "OK"

    @rpc("Input.Home")
    def input_home(self, _params: dict[str, Any]) -> str:
        self.close_keyboard()
        self.window = HOME
        return "OK"

    @rpc("Input.SendText")
    def send_text(self, params: dict[str, Any]) -> str:
        if self.keyboard:
            self.keyboard.value = params["text"]
            if params.get("done", True):
                self.close_keyboard(params["text"])
        return "OK"

    # --- settings ----------------------------------------------------------------------

    @rpc("Settings.GetSettings")
    def get_settings(self, params: dict[str, Any]) -> Any:
        return self.settings_answer(params)

    @rpc("Settings.GetSettingValue")
    def get_setting_value(self, params: dict[str, Any]) -> Any:
        return self.setting_value(params)

    @rpc("Settings.SetSettingValue")
    def set_setting_value(self, params: dict[str, Any]) -> bool:
        return self.set_setting(params)

    @rpc("Settings.ResetSettingValue")
    def reset_setting_value(self, params: dict[str, Any]) -> str:
        return self.reset_setting(params)

    @rpc("JSONRPC.Introspect")
    def introspect(self, _params: dict[str, Any]) -> Any:
        if self.store.introspect is None:
            raise invalid_params()
        return self.store.introspect
