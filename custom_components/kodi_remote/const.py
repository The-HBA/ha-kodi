"""Constants of the Kodi integration (names fixed by docs/contracts.md)."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "kodi_remote"
NAME: Final = "Kodi Remote"

#: Contract version of docs/contracts.md that this code follows.
CONTRACT_VERSION: Final = 2

#: Oldest Kodi JSON-RPC API the integration accepts (Kodi 19 Matrix and newer).
MIN_JSONRPC_MAJOR: Final = 13

DEFAULT_PORT: Final = 8080
DEFAULT_WS_PORT: Final = 9090
DEFAULT_SCAN_INTERVAL_ACTIVE: Final = 1.0
DEFAULT_SCAN_INTERVAL_IDLE: Final = 10.0
DEFAULT_SUBTITLE_TIMEOUT: Final = 15

#: Zeroconf service of Kodi's web server.
ZEROCONF_TYPE: Final = "_xbmc-jsonrpc-h._tcp.local."

CONF_WS_PORT: Final = "ws_port"
CONF_SCAN_INTERVAL_ACTIVE: Final = "scan_interval_active"
CONF_SCAN_INTERVAL_IDLE: Final = "scan_interval_idle"
CONF_USE_WEBSOCKET: Final = "use_websocket"
CONF_SHOW_PANEL: Final = "show_panel"
CONF_OPEN_ADMIN: Final = "open_admin"
CONF_TURN_OFF_ACTION: Final = "turn_off_action"
CONF_SUBTITLE_TIMEOUT: Final = "subtitle_timeout"
CONF_WAKE_MAC: Final = "wake_mac"
CONF_WAKE_BROADCAST: Final = "wake_broadcast"

#: Event fired by the call_method action (same data as the built-in integration's event).
EVENT_CALL_METHOD_RESULT: Final = "kodi_remote_call_method_result"

#: Error codes shared by the websocket commands and the actions (contracts, "Errors").
ERROR_CODES: Final = (
    "invalid_format",
    "not_found",
    "unauthorized",
    "kodi_unreachable",
    "kodi_auth",
    "kodi_error",
    "timeout",
    "no_player",
    "not_playable",
    "not_supported",
    "setting_rejected",
    "download_failed",
    "conflict",
)
