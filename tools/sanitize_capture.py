"""
Turn a raw Kodi recording into public test fixtures, or check that fixtures are clean.

    python tools/sanitize_capture.py <raw recording> tests/fixtures/kodi21
    python tools/sanitize_capture.py --check tests/fixtures/kodi21

Addresses, host names, ids, tokens, logins, user names, local paths and private titles are
replaced by stable placeholders. Personal names are found two ways: by where they sit (media
server library names, home videos, playlists, the music library) and by an optional private
list of words, one per line, in `captures/private-terms.txt` next to this repository.
Sanitising adds the library names and home video titles it finds to that list, so a later
check catches them anywhere. `--check` never prints what it found, only where and what kind.
"""

from __future__ import annotations

import argparse
import base64
import binascii
from datetime import UTC, datetime
import ipaddress
import json
from pathlib import Path
import re
import sys
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, quote, quote_plus, unquote, urlsplit

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.kodi_capture import ROOT, call_filename

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

PRIVATE_TERMS = ROOT / "captures" / "private-terms.txt"
ENV_FILE = ROOT / ".env"

# A percent escape ends in a hex digit or number, so it must not hide what follows it.
_START = r"(?:(?<=%[0-9a-fA-F]{2})|(?<![0-9a-fA-F]))"
HEX_ID = re.compile(_START + r"[0-9a-fA-F]{32}(?![0-9a-fA-F])")
GUID = re.compile(
    _START + r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
PLACEHOLDER_GUID = re.compile(r"00000000-0000-0000-0000-\d{12}")
IPV4 = re.compile(r"(?:(?<=%[0-9a-fA-F]{2})|(?<![\d.]))(?:\d{1,3}\.){3}\d{1,3}(?![\d]|\.\d)")
IPV6 = re.compile(r"(?<![\w:])[0-9a-fA-F]{0,4}(?::[0-9a-fA-F]{0,4}){2,7}(?![\w:])")
MAC = re.compile(r"(?<![0-9a-fA-F:])(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}(?![0-9a-fA-F:])")
MAC_PLACEHOLDER = "00:00:5E:00:53:01"
DOCUMENTATION = [
    ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")
]
NETWORK_SCHEMES = r"(?:https?|smb|nfs|ftps?|sftp|davs?|rtsp|rtmp|upnp|wss?)"
URL_HOST = re.compile(
    rf"({NETWORK_SCHEMES}(?:://|%3a%2f%2f))((?:(?!%2f|%3a|%3f)[^/\\\s\"'?&#|:@<>])+)", re.IGNORECASE
)
PUBLIC_HOSTS = {
    "localhost",
    "kodi.tv",
    "kodi.wiki",
    "xbmc.org",
    "mirrors.kodi.tv",
    "image.tmdb.org",
    "www.themoviedb.org",
    "assets.fanart.tv",
    "artworks.thetvdb.com",
    "www.youtube.com",
    "github.com",
}
LOCAL_NAME = re.compile(
    r"(?:(?<=%[0-9a-fA-F]{2})|(?<![\w%-]))(?:[\w-]+\.)+(?:local|lan|home\.arpa|home|internal)"
    r"(?![\w-]|\.\w)",
    re.IGNORECASE,
)
# A Kodi scraper add-on id and a JSON-RPC method.
NOT_HOSTS = {"metadata.local", "input.home"}
URL_CREDENTIALS = re.compile(r"(://)[^/\s\"'@]+:[^/\s\"'@]*@")
TOKEN = re.compile(
    r"((?:api_key|apikey|access_?token|token|x-emby-token|x-mediabrowser-token)(?:=|%3d))"
    r"(?!token-1)[\w.-]+",
    re.IGNORECASE,
)
SECRET_KEY = re.compile(
    r"(?:^|[._-])(?:password|passwd|token|api_?key|access_?token|authorization)$", re.IGNORECASE
)
SECRET_SETTING = re.compile(r"(?:password|passwd|token|api_?key)$", re.IGNORECASE)
SECRET_PLACEHOLDERS = ("", "token-1", "secret-removed")
BASIC_AUTH = re.compile(
    r"\bBasic(?:\s|%20|\+)+([A-Za-z0-9+/]{4,}={0,2})(?![\w+/=-])", re.IGNORECASE
)
EMAIL = re.compile(
    r"[\w.+-]+@(?!(?:[\w-]+\.)*example\.(?:com|org|net)\b)(?:[\w-]+\.)+"
    r"(?!(?:png|jpe?g|gif|svg|xml|example)\b)[A-Za-z]{2,}"
)
# Folders on the box or on the network. A path inside a longer one (".../media/") is not one.
LOCAL_PATH = re.compile(r"(?<![\w.-])(?:/storage/|/var/media/|/media/)[^\"'|?&<>\\\n]*")
STANDARD_PATH = re.compile(
    r"/storage/(?:\.kodi(?:/.*)?|screenshots/*|backup/*(?:\d+\.tar/*)?"
    r"|source-\d+/(?:item(?:\.[A-Za-z0-9]{2,5})?/*)?)"
)
NET_PATH = re.compile(r"(?:smb|nfs)://[^\"'|<>\s]+", re.IGNORECASE)
CLEAN_NET_PATH = re.compile(
    r"(?:smb|nfs)://host-\d+\.example/source-\d+/(?:item(?:\.[A-Za-z0-9]{2,5})?/*)?"
)
ENCODED_PATH = re.compile(
    r"(?:%2f(?:storage|media|var%2fmedia)%2f|(?:smb|nfs)%3a%2f%2f)[^/\"'\s?&|]*", re.IGNORECASE
)
UNC_PATH = re.compile(r"(?<![\w\\])\\\\[\w.$-]+\\[^\"'|?<>\n]*")
CLEAN_UNC = re.compile(r"\\\\host-\d+\.example\\source-\d+")
# A language add-on id ends in the country whose variant is installed.
LANGUAGE_REGION = re.compile(r"(resource\.language\.[a-z]{2,3}_)(?!gb\b|xx\b)([a-z]{2})\b")
# A time with the box's offset says where it is; fixtures keep UTC.
TIMESTAMP = re.compile(
    r"(\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d)?)(\.\d+)?(Z|[+-]\d\d:?\d\d)", re.IGNORECASE
)
ZONE_NAME = re.compile(
    r"(?<![\w/])(?:Africa|America|Antarctica|Arctic|Asia|Atlantic|Australia|Europe|Indian|Pacific)"
    r"/[A-Z][A-Za-z_+-]*(?:/[A-Z][A-Za-z_]*)?(?![\w/])"
)
ZONE_PLACEHOLDER = "Europe/London"
# Info labels that hold the box's own name.
HOST_LABEL = re.compile(
    r"(?:\w+\.)?(?:Hostname|FriendlyName|DeviceName|ComputerName)", re.IGNORECASE
)
HOST_PLACEHOLDERS = ("Kodi (kodi-box)", "kodi-box", "localhost", "")
# The port next to a placeholder address: a server's real port says something too.
PLACEHOLDER_PORT = re.compile(r"((192\.0\.2\.\d+|host-\d+\.example)(?::|%3a))(\d+)", re.IGNORECASE)
BOX_ADDRESS, BOX_PORT, SERVER_PORT = "192.0.2.1", "8080", "8000"
USER_PATH = re.compile(
    r"(?<!special:/)((?:/home/|/Users/|[A-Z]:\\Users\\))(?!user-1)([^/\\\s\"']+)"
)
FILENAME_PARAM = re.compile(r"([?&]filename=)([^&\"'\s]*)")
CLEAN_FILENAME = re.compile(r"item(?:\.[A-Za-z0-9]{2,5})?")
PLACEHOLDERS = {
    "<redacted-host>": "192.0.2.1",
    "<redacted-port>": "8080",
    "<redacted-user>": "user-1",
    "<redacted-pass>": "secret-removed",
}

# Settings that say who or where the owner is, and what stands in for each.
SETTING_PLACEHOLDERS: dict[str, str | int] = {
    "services.devicename": "kodi-box",
    "services.deviceuuid": "00000000-0000-0000-0000-000000000001",
    "services.webserverusername": "user-1",
    "services.webserverpassword": "secret-removed",
    "services.webserverport": 8080,
    "services.airplaypassword": "",
    "smb.workgroup": "WORKGROUP",
    "smb.winsserver": "",
    "network.httpproxyserver": "",
    "network.httpproxyusername": "",
    "network.httpproxypassword": "",
    "gamesachievements.username": "",
    "gamesachievements.password": "",
    "pvrparental.pin": "",
    "locale.timezonecountry": "United Kingdom",
    "locale.timezone": "Europe/London",
}
FRIENDLY_NAME = "Kodi (kodi-box)"
HOST_PLACEHOLDER = "kodi-box"
# Names Kodi and Jellyfin give by themselves. Any other library name was chosen by the owner.
GENERIC_LABELS = {
    "Movies",
    "Shows",
    "TV Shows",
    "Music",
    "Music videos",
    "Collections",
    "Playlists",
    "Home videos",
    "Favorite Movies",
    "Favorite Shows",
    "Favorite Episodes",
    "Recently added",
    "In Progress",
    "Favourites",
    "Next page",
}
SEASON_LABEL = re.compile(r"Specials|Season \d+")
JELLYFIN = "plugin://plugin.video.jellyfin/"
# Info labels that name what plays.
TITLE_LABEL = re.compile(
    r"(?:VideoPlayer|MusicPlayer|Player|ListItem)\."
    r"(?:\w*title|\w*file\w*|\w*path|\w*artist|album|plot\w*|tagline|label2?|set)",
    re.IGNORECASE,
)
MUSIC_FIELDS = {"artist": "Artist", "albumartist": "Artist", "displayartist": "Artist"}
MUSIC_KINDS = {"artist": "Artist", "album": "Album", "song": "Song"}
NAME_PLACEHOLDER = re.compile(
    r"(?:Artist|Album|Song|Library|Family video|Private item|Private term) \d+"
)


# --- Where private names sit -------------------------------------------------------------

Slot = tuple[Any, Any, str]  # container, key or index, kind of placeholder


def _name_slots(item: dict[str, Any], kind: str) -> Iterator[Slot]:
    """Every name field of one music, home video or playlist entry."""
    for key in ("label", "title"):
        if isinstance(item.get(key), str):
            yield item, key, kind
    for key in (*MUSIC_FIELDS, "album"):
        value = item.get(key)
        field_kind = MUSIC_FIELDS.get(key, "Album")
        if isinstance(value, str):
            yield item, key, field_kind
        elif isinstance(value, list):
            yield from ((value, i, field_kind) for i, v in enumerate(value) if isinstance(v, str))


def _private_folder(directory: str) -> str | None:
    """Return the placeholder kind for an add-on folder holding personal titles."""
    if not directory.startswith(JELLYFIN):
        return None
    folder_type = (parse_qs(urlsplit(directory).query).get("type") or [""])[0].lower()
    if folder_type == "homevideos":
        return "Family video"
    return "Private item" if folder_type in ("playlists", "audio", "folders") else None


def _path_style_folder(directory: str) -> bool:
    """Whether a Jellyfin folder is addressed by path, without saying what it holds."""
    if not directory.startswith(JELLYFIN):
        return False
    parts = urlsplit(directory)
    return bool(parts.path.strip("/")) and "type" not in parse_qs(parts.query)


def _entries(value: Any) -> Iterator[dict[str, Any]]:
    """Every dict anywhere inside a JSON value."""
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _entries(child)
    elif isinstance(value, list):
        for child in value:
            yield from _entries(child)


def public_states(calls: list[dict[str, Any]]) -> set[str]:
    """States in which the playing item is known to be an ordinary library item."""
    states = set()
    for call in calls:
        if call.get("method") != "Player.GetItem" or not isinstance(call.get("result"), dict):
            continue
        item = call["result"].get("item") or {}
        if item.get("type") not in (None, "", "unknown"):
            states.add(str(call.get("state")))
    return states


def library_names(calls: list[dict[str, Any]]) -> set[str]:
    """The names the owner gave the media server's libraries."""
    names: set[str] = set()
    for call in calls:
        if str((call.get("params") or {}).get("directory")) != JELLYFIN:
            continue
        for entry in (call.get("result") or {}).get("files") or []:
            file = str(entry.get("file", ""))
            is_library = file.startswith("library://") or "mode=browse" in file
            label = entry.get("label")
            if is_library and label and label not in GENERIC_LABELS:
                names.add(label)
    return names


def _folder_slots(directory: str, result: dict[str, Any]) -> Iterator[Slot]:
    """Names in an add-on or library folder."""
    folder_kind = _private_folder(directory)
    path_style = _path_style_folder(directory)
    for entry in _entries(result):
        kind = str(entry.get("type", ""))
        label = str(entry.get("label", ""))
        if "filetype" not in entry or label in GENERIC_LABELS:
            continue
        if folder_kind:
            yield from _name_slots(entry, folder_kind)
        elif kind in MUSIC_KINDS:
            yield from _name_slots(entry, MUSIC_KINDS[kind])
        elif path_style and kind in ("", "unknown") and not SEASON_LABEL.fullmatch(label):
            yield from _name_slots(entry, "Family video")


def private_slots(call: dict[str, Any], public: set[str] = frozenset()) -> Iterator[Slot]:
    """
    Find the places in one recorded call that hold personal names.

    `public` names the states in which an ordinary library item plays (see `public_states`).
    """
    method = str(call.get("method", ""))
    result = call.get("result")
    if not isinstance(result, dict):
        return
    if method.startswith("AudioLibrary."):
        yield from _music_library_slots(result)
    elif method.startswith("Files."):
        yield from _folder_slots(str((call.get("params") or {}).get("directory", "")), result)
    elif method in ("Player.GetItem", "Playlist.GetItems"):
        for entry in _entries(result):
            kind = str(entry.get("type", ""))
            if kind == "unknown" and "label" in entry:
                yield from _name_slots(entry, "Family video")
            elif kind in MUSIC_KINDS:
                yield from _name_slots(entry, MUSIC_KINDS[kind])
    elif method == "XBMC.GetInfoLabels" and call.get("state") not in public:
        yield from (
            (result, key, "Family video")
            for key, value in result.items()
            if TITLE_LABEL.fullmatch(key) and isinstance(value, str)
        )


def _music_library_slots(result: dict[str, Any]) -> Iterator[Slot]:
    """Name fields of the artists, albums and songs an AudioLibrary method answers."""
    for key, value in result.items():
        kind = next((k for k in MUSIC_KINDS if key.startswith(k)), None)
        if kind is None:
            continue
        for entry in value if isinstance(value, list) else [value]:
            if isinstance(entry, dict):
                yield from _name_slots(entry, MUSIC_KINDS[kind])


def _distinctive(title: str) -> bool:
    """
    Whether a title is safe to replace everywhere it appears.

    A single plain word ("Private", "Holiday") is also ordinary text; those are only replaced
    where they sit.
    """
    return len(title) >= 4 and not (title.isascii() and title.isalpha())  # noqa: PLR2004


# --- Reading the private list ------------------------------------------------------------


def load_terms(path: Path) -> list[str]:
    if not path.is_file():
        return []
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def term_pattern(term: str) -> re.Pattern[str]:
    """Match a private term as a whole word, also percent-encoded."""
    forms = {term, quote(term, safe=""), quote_plus(term)}
    body = "|".join(re.escape(f) for f in sorted(forms, key=len, reverse=True))
    return re.compile(rf"(?<![^\W_])(?:{body})(?![^\W_])", re.IGNORECASE)


def _is_private_ip(text: str) -> bool:
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    if address.is_loopback or address.is_unspecified or text.startswith("255."):
        return False
    return not any(address.version == n.version and address in n for n in DOCUMENTATION)


def _is_private_host(host: str) -> bool:
    host = host.lower().rstrip(".")
    if host in PUBLIC_HOSTS or host.endswith(".example") or host in ("<redacted-host>", "[::1]"):
        return False
    if IPV4.fullmatch(host):
        return _is_private_ip(host)
    # "%…" and "{…" are format templates, not hosts.
    return not host.startswith(("%", "{", "$"))


# --- Sanitising --------------------------------------------------------------------------


class Sanitizer:
    """Replace private values with placeholders that stay the same across all files."""

    def __init__(self, terms: list[str]) -> None:
        self.terms = list(terms)
        self.maps: dict[str, dict[str, str]] = {}
        self.names: dict[str, str] = {}
        self._patterns: list[tuple[re.Pattern[str], str]] = []
        self.libraries: dict[str, str] = {}
        self.public: set[str] = set()

    def stable(self, group: str, original: str, make: Callable[[int], str]) -> str:
        seen = self.maps.setdefault(group, {})
        key = original.lower()
        if key not in seen:
            seen[key] = make(len(seen) + 1)
        return seen[key]

    def name(self, original: str, kind: str) -> str:
        if not original or original in GENERIC_LABELS or NAME_PLACEHOLDER.fullmatch(original):
            return original
        if original not in self.names:
            used = sum(1 for v in self.names.values() if v.startswith(f"{kind} "))
            self.names[original] = f"{kind} {used + 1}"
        return self.names[original]

    def _ip(self, match: re.Match[str]) -> str:
        text = match.group(0)
        if not _is_private_ip(text):
            return text
        if ":" in text:
            return self.stable("ip6", text, lambda n: f"2001:db8::{n:x}")
        return self.stable("ip", text, lambda n: f"192.0.2.{9 + n}")

    def _host(self, match: re.Match[str]) -> str:
        host = match.group(2)
        if IPV4.fullmatch(host) or not _is_private_host(host):
            return match.group(0)
        return match.group(1) + self.stable("host", host, lambda n: f"host-{n}.example")

    def _local(self, match: re.Match[str]) -> str:
        if match.group(0).lower() in NOT_HOSTS:
            return match.group(0)
        return self.stable("host", match.group(0), lambda n: f"host-{n}.example")

    @staticmethod
    def _utc(match: re.Match[str]) -> str:
        """The same moment in UTC, with `Z`."""
        stamp, fraction, zone = match.groups()
        zone = "+00:00" if zone.upper() == "Z" else zone
        full = stamp if stamp.count(":") == 2 else f"{stamp}:00"  # noqa: PLR2004
        moment = datetime.fromisoformat(f"{full}{fraction or ''}{zone}").astimezone(UTC)
        shown = moment.strftime("%Y-%m-%dT%H:%M:%S" if stamp.count(":") == 2 else "%Y-%m-%dT%H:%M")  # noqa: PLR2004
        return f"{shown}{fraction or ''}Z"

    def _version_or_ip(self, match: re.Match[str]) -> str:
        """Under a version key, a public dotted quad is a version number: `1.2.3+4`."""
        text = match.group(0)
        try:
            private = ipaddress.ip_address(text).is_private
        except ValueError:
            return text
        if private:
            return self._ip(match)
        head, _, last = text.rpartition(".")
        return f"{head}+{last}"

    def _local_path(self, match: re.Match[str]) -> str:
        path = match.group(0)
        if STANDARD_PATH.fullmatch(path):
            return path
        return self.stable("path", path, lambda n: f"/storage/source-{n}/{_item_name(path)}")

    def _net_path(self, match: re.Match[str]) -> str:
        path = match.group(0)
        if CLEAN_NET_PATH.fullmatch(path):
            return path
        scheme = path.partition(":")[0].lower()
        return self.stable(
            "net", path, lambda n: f"{scheme}://host-1.example/source-{n}/{_item_name(path)}"
        )

    def _unc(self, match: re.Match[str]) -> str:
        return self.stable("unc", match.group(0), lambda n: f"\\\\host-1.example\\source-{n}")

    def _paths(self, value: str) -> str:
        value = NET_PATH.sub(self._net_path, value)
        value = UNC_PATH.sub(self._unc, value)
        return LOCAL_PATH.sub(self._local_path, value)

    def _encoded_path(self, match: re.Match[str]) -> str:
        decoded = unquote(match.group(0))
        clean = self._paths(decoded)
        return match.group(0) if clean == decoded else quote(clean, safe="")

    @staticmethod
    def _port(match: re.Match[str]) -> str:
        box = match.group(2) == BOX_ADDRESS and match.group(3) == BOX_PORT
        return match.group(0) if box else f"{match.group(1)}{SERVER_PORT}"

    def text(self, value: str, *, version: bool = False) -> str:
        for marker, replacement in PLACEHOLDERS.items():
            value = value.replace(marker, replacement)
        value = URL_CREDENTIALS.sub(r"\1", value)
        value = BASIC_AUTH.sub("Basic secret-removed", value)
        value = EMAIL.sub("user-1@example.com", value)
        value = ENCODED_PATH.sub(self._encoded_path, value)
        value = self._paths(value)
        value = TOKEN.sub(r"\1token-1", value)
        value = FILENAME_PARAM.sub(self._filename, value)
        value = HEX_ID.sub(
            lambda m: self.stable("item", m.group(0), lambda n: f"item-{n:04d}"), value
        )
        value = GUID.sub(self._guid, value)
        value = MAC.sub(MAC_PLACEHOLDER, value)
        value = URL_HOST.sub(self._host, value)
        value = IPV4.sub(self._version_or_ip if version else self._ip, value)
        value = IPV6.sub(self._ip, value)
        value = LOCAL_NAME.sub(self._local, value)
        value = USER_PATH.sub(r"\1user-1", value)
        value = TIMESTAMP.sub(self._utc, value)
        value = ZONE_NAME.sub(ZONE_PLACEHOLDER, value)
        value = LANGUAGE_REGION.sub(r"\1xx", value)
        value = PLACEHOLDER_PORT.sub(self._port, value)
        for pattern, replacement in self._patterns:
            value = pattern.sub(replacement, value)
        return value

    def _filename(self, match: re.Match[str]) -> str:
        suffix = Path(unquote(match.group(2).replace("+", " "))).suffix
        return f"{match.group(1)}item{suffix if re.fullmatch(r'.[A-Za-z0-9]{2,5}', suffix) else ''}"

    def _guid(self, match: re.Match[str]) -> str:
        text = match.group(0)
        if PLACEHOLDER_GUID.fullmatch(text):
            return text
        return self.stable("guid", text, lambda n: f"00000000-0000-0000-0000-{n + 1:012d}")

    def walk(self, value: Any, key: str = "") -> Any:
        if isinstance(value, list):
            return [self.walk(v, key) for v in value]
        if isinstance(value, dict):
            return {self.text(k): self.walk(v, k) for k, v in value.items()}
        if SECRET_KEY.search(key) and _is_secret(value):
            return "token-1" if isinstance(value, str) else 0
        if not isinstance(value, str):
            return value
        if value in self.libraries:
            return self.libraries[value]
        return self.text(value, version="version" in key.lower())

    def scrub_special(self, call: dict[str, Any]) -> None:
        """Replace values that are private because of what they describe."""
        result = call.get("result")
        for entry in _entries(result):
            placeholder = _setting_placeholder(entry.get("id"))
            if placeholder is not None:
                _scrub_setting(entry, placeholder)
            for key, value in entry.items():
                if HOST_LABEL.fullmatch(key) and isinstance(value, str) and value:
                    entry[key] = FRIENDLY_NAME if "FriendlyName" in key else HOST_PLACEHOLDER
        placeholder = _setting_placeholder((call.get("params") or {}).get("setting"))
        if placeholder is not None and isinstance(result, dict):
            _scrub_setting(result, placeholder)

    def collect(self, calls: list[dict[str, Any]]) -> list[str]:
        """
        Give every personal name its placeholder.

        Returns the library names and home video titles that are also replaced wherever else
        they appear.
        """
        self.public = public_states(calls)
        for number, name in enumerate(sorted(library_names(calls)), start=1):
            self.libraries[name] = self.names[name] = f"Library {number}"
        found = [name for name in self.libraries if _distinctive(name)]
        for call in calls:
            for container, key, kind in private_slots(call, self.public):
                original = container[key]
                self.name(original, kind)
                if kind == "Family video" and original in self.names and _distinctive(original):
                    found.append(original)
        found = sorted(set(found))
        known = {t.lower() for t in self.terms}
        self.terms += [v for v in found if v.lower() not in known]
        for index, term in enumerate(sorted(self.terms, key=len, reverse=True), start=1):
            replacement = self.names.get(term, f"Private term {index}")
            self._patterns.append((term_pattern(term), replacement))
        return found

    def call(self, call: dict[str, Any]) -> dict[str, Any]:
        for container, key, kind in list(private_slots(call, self.public)):
            container[key] = self.name(container[key], kind)
        self.scrub_special(call)
        return self.walk(call)


def _is_secret(value: Any) -> bool:
    """Whether the value under a password or token key is not already a placeholder."""
    if isinstance(value, bool) or not isinstance(value, str | int | float):
        return False
    return value not in (*SECRET_PLACEHOLDERS, 0)


def _setting_placeholder(setting: Any) -> str | int | None:
    """What stands in for a private setting; None for a setting that is not private."""
    if not isinstance(setting, str):
        return None
    if setting in SETTING_PLACEHOLDERS:
        return SETTING_PLACEHOLDERS[setting]
    return "" if SECRET_SETTING.search(setting) else None


def _item_name(path: str) -> str:
    """`item.<ext>` for a file, nothing for a folder."""
    suffix = "" if path.endswith("/") else Path(path).suffix
    return f"item{suffix}" if re.fullmatch(r"\.[A-Za-z0-9]{2,5}", suffix) else ""


def _scrub_setting(entry: dict[str, Any], placeholder: str | int) -> None:
    """Replace every field of a setting (or of its value answer) that can show the value."""
    for key in ("value", "default"):
        if key in entry:
            entry[key] = [placeholder] if isinstance(entry[key], list) else placeholder
    for key in ("minimum", "maximum"):
        if isinstance(entry.get(key), str):
            entry[key] = placeholder
    if entry.get("options"):
        entry["options"] = [{"label": str(placeholder), "value": placeholder}]


def sanitize(raw: Path, out: Path, terms_file: Path = PRIVATE_TERMS) -> int:
    """Write sanitised copies of a recording; return the number of call files."""
    files = sorted(raw.glob("*__*.json"))
    if not files:
        sys.exit(f"{raw} holds no recorded calls")
    calls = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    calls.sort(key=lambda c: c["recorded"])
    sanitizer = Sanitizer(load_terms(terms_file))
    found = sanitizer.collect(calls)
    if found and terms_file.parent.is_dir():
        listed = {t.lower() for t in load_terms(terms_file)}
        new = [v for v in found if v.lower() not in listed]
        if new:
            with terms_file.open("a", encoding="utf-8") as handle:
                handle.write("".join(f"{v}\n" for v in new))

    out.mkdir(parents=True, exist_ok=True)
    for old in [*out.glob("*__*.json"), out / "introspect.json", out / "notes.md"]:
        old.unlink(missing_ok=True)
    for call in calls:
        clean = sanitizer.call(call)
        path = call_filename(out, clean["method"], clean["params"], clean["state"])
        path.write_text(json.dumps(clean, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    introspect = raw / "introspect.json"
    if introspect.is_file():
        data = sanitizer.walk(json.loads(introspect.read_text(encoding="utf-8")))
        (out / "introspect.json").write_text(
            json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    notes = raw / "notes.md"
    if notes.is_file():
        lines = notes.read_text(encoding="utf-8").splitlines()
        text = "\n".join(sanitizer.text(line) for line in lines)
        (out / "notes.md").write_text(text + "\n", encoding="utf-8")
    return len(calls)


# --- Checking ----------------------------------------------------------------------------


def _basic_login(match: re.Match[str]) -> bool:
    try:
        decoded = base64.b64decode(match.group(1), validate=True).decode()
    except binascii.Error, UnicodeDecodeError:
        return False
    return ":" in decoded and decoded.isprintable()


def _offset_time(match: re.Match[str]) -> bool:
    zone = match.group(3)
    return zone.upper() != "Z" and zone.lstrip("+-").replace(":", "") != "0000"


def _bad_port(match: re.Match[str]) -> bool:
    port = match.group(3)
    return port != SERVER_PORT and not (match.group(2) == BOX_ADDRESS and port == BOX_PORT)


# What must not be found: a description, the pattern, and which matches are private.
RULES: list[tuple[str, re.Pattern[str], Callable[[re.Match[str]], bool]]] = [
    ("IP address", IPV4, lambda m: _is_private_ip(m.group(0))),
    ("IPv6 address", IPV6, lambda m: _is_private_ip(m.group(0))),
    ("host name", URL_HOST, lambda m: _is_private_host(m.group(2))),
    ("local host name", LOCAL_NAME, lambda m: m.group(0).lower() not in NOT_HOSTS),
    ("server port", PLACEHOLDER_PORT, _bad_port),
    ("time with a time zone offset", TIMESTAMP, _offset_time),
    ("time zone name", ZONE_NAME, lambda m: m.group(0) != ZONE_PLACEHOLDER),
    ("language region", LANGUAGE_REGION, lambda _: True),
    ("MAC address", MAC, lambda m: m.group(0).upper() != MAC_PLACEHOLDER),
    ("32 digit id", HEX_ID, lambda _: True),
    ("GUID", GUID, lambda m: not PLACEHOLDER_GUID.fullmatch(m.group(0))),
    ("URL with a login", URL_CREDENTIALS, lambda _: True),
    ("Basic authorization", BASIC_AUTH, _basic_login),
    ("email address", EMAIL, lambda _: True),
    ("token", TOKEN, lambda _: True),
    ("user name in a path", USER_PATH, lambda _: True),
    ("local path", LOCAL_PATH, lambda m: not STANDARD_PATH.fullmatch(m.group(0))),
    ("network path", NET_PATH, lambda m: not CLEAN_NET_PATH.fullmatch(m.group(0))),
    ("UNC path", UNC_PATH, lambda m: not CLEAN_UNC.fullmatch(m.group(0))),
]


def _text_findings(text: str, terms: list[re.Pattern[str]]) -> Iterator[str]:
    """Kinds of private value in one string; the value itself is never returned."""
    for form in {text, unquote(unquote(text))}:
        for label, pattern, is_private in RULES:
            if any(is_private(m) for m in pattern.finditer(form)):
                yield label
        for number, pattern in enumerate(terms, start=1):
            if pattern.search(form):
                yield f"private term #{number}"
    for match in FILENAME_PARAM.finditer(text):
        if not CLEAN_FILENAME.fullmatch(match.group(2)):
            yield "file name in a URL"


def _value_findings(
    value: Any, terms: list[re.Pattern[str]], field: str = "", key: str = ""
) -> Iterator[tuple[str, str]]:
    """(field, kind) for everything private inside a JSON value, keys included."""
    if isinstance(value, dict):
        for name, child in value.items():
            kinds = list(_text_findings(name, terms))
            # A private key must not show up in the field of what sits under it.
            inner = f"{field}.{'?' if kinds else name}".lstrip(".")
            yield from ((inner, f"{kind} in a key") for kind in kinds)
            yield from _value_findings(child, terms, inner, name)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _value_findings(child, terms, f"{field}[{index}]", key)
    else:
        if SECRET_KEY.search(key) and _is_secret(value):
            yield field, "password or token"
        if isinstance(value, str):
            yield from ((field, kind) for kind in _text_findings(value, terms))


def _setting_findings(setting: str, entry: dict[str, Any]) -> Iterator[str]:
    """Fields of a private setting that still hold something else than its placeholder."""
    placeholder = _setting_placeholder(setting)
    allowed = (placeholder, str(placeholder), "secret-removed", "", None)
    for key in ("value", "default", "minimum", "maximum"):
        values = entry.get(key)
        for value in values if isinstance(values, list) else [values]:
            number = key in ("minimum", "maximum") and not isinstance(value, str)
            if not number and value not in allowed:
                yield f"setting {setting}: {key}"
    for option in entry.get("options") or []:
        parts = option.values() if isinstance(option, dict) else [option]
        if any(part not in allowed for part in parts):
            yield f"setting {setting}: options"


def _structure_findings(call: dict[str, Any], public: set[str]) -> Iterator[str]:
    """Personal names and settings that were not replaced, judged by where they sit."""
    for container, key, _kind in private_slots(call, public):
        value = container[key]
        if value and value not in GENERIC_LABELS and not NAME_PLACEHOLDER.fullmatch(value):
            yield f"{key}: personal name"
    if any(not NAME_PLACEHOLDER.fullmatch(name) for name in library_names([call])):
        yield "label: library name"
    result = call.get("result")
    for entry in _entries(result):
        if _setting_placeholder(entry.get("id")) is not None:
            yield from _setting_findings(entry["id"], entry)
        for key, value in entry.items():
            if HOST_LABEL.fullmatch(key) and value not in HOST_PLACEHOLDERS:
                yield f"{key}: box name"
    asked = (call.get("params") or {}).get("setting")
    if _setting_placeholder(asked) is not None and isinstance(result, dict):
        yield from _setting_findings(asked, result)


def _env_values(path: Path) -> list[str]:
    """Host and password of the real box, to look for; they are never printed."""
    if not path.is_file():
        return []
    values = []
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        value = value.strip().strip("\"'")
        if sep and key.strip() in ("kodi_host", "kodi_pass") and len(value) >= 4:  # noqa: PLR2004
            values.append(value)
    return values


def check(folder: Path, terms_file: Path = PRIVATE_TERMS, env_file: Path = ENV_FILE) -> list[str]:
    """List where something private is left, as `file: field: kind`."""
    terms = [term_pattern(t) for t in load_terms(terms_file)]
    secrets = _env_values(env_file)
    documents: list[tuple[Path, str, Any]] = []
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        content = path.read_text(encoding="utf-8", errors="replace")
        data = json.loads(content) if path.suffix == ".json" else content.splitlines()
        documents.append((path.relative_to(folder), content, data))
    calls = [d for _, _, d in documents if isinstance(d, dict) and "method" in d]
    public = public_states(calls)
    findings: dict[str, None] = {}
    for name, content, data in documents:
        found = [f"file name: {kind}" for kind in _text_findings(str(name), terms)]
        if any(s in content for s in secrets):
            found.append("the box's address or password")
        if isinstance(data, dict) and "method" in data:
            found += _structure_findings(data, public)
        found += [f"{field or 'text'}: {kind}" for field, kind in _value_findings(data, terms)]
        findings.update({f"{name}: {f}": None for f in found})
    return list(findings)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip())
    parser.add_argument("raw", type=Path, nargs="?", help="raw recording folder")
    parser.add_argument("out", type=Path, nargs="?", help="folder for the sanitised fixtures")
    parser.add_argument("--check", type=Path, metavar="FOLDER", help="look for private values")
    parser.add_argument("--terms", type=Path, default=PRIVATE_TERMS, help="private word list")
    args = parser.parse_args(argv)

    if args.check:
        if not args.check.is_dir() or not any(args.check.rglob("*.json")):
            print(f"{args.check}: no recording to check")
            return 2
        if not args.terms.is_file():
            print("warning: no private word list found, only the general rules were used")
        findings = check(args.check, args.terms)
        for finding in findings[:40]:
            print(finding)
        print(f"{len(findings)} private value(s) found" if findings else "clean")
        return 1 if findings else 0
    if not args.raw or not args.out:
        parser.error("give a raw folder and an output folder, or --check FOLDER")
    count = sanitize(args.raw, args.out, args.terms)
    print(f"{count} calls written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
