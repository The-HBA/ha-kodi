"""A size-limited in-memory picture cache (no Home Assistant imports)."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from typing import Final

MAX_CACHE_BYTES: Final = 64 * 1024 * 1024
MAX_PICTURE_BYTES: Final = 10 * 1024 * 1024


def sniff_image_type(body: bytes) -> str | None:
    """Name a picture by its first bytes: PNG, JPEG, GIF or WebP, else None.

    Kodi's web server sends pictures without any Content-Type header. SVG is never named: it
    can carry script.
    """
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if body.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if body.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return "image/webp"
    return None


@dataclass(frozen=True, slots=True)
class Picture:
    """One cached picture."""

    body: bytes
    content_type: str


class PictureCache:
    """Pictures by key; the least recently used go first once the total passes the limit."""

    def __init__(
        self, max_bytes: int = MAX_CACHE_BYTES, max_picture: int = MAX_PICTURE_BYTES
    ) -> None:
        """Set the limits in bytes: the whole cache and one picture."""
        self.max_bytes = max_bytes
        self.max_picture = max_picture
        self.size = 0
        self._items: OrderedDict[str, Picture] = OrderedDict()

    def __len__(self) -> int:
        """Return the number of pictures kept."""
        return len(self._items)

    def get(self, key: str) -> Picture | None:
        """Return a picture and mark it as used most recently."""
        picture = self._items.get(key)
        if picture is not None:
            self._items.move_to_end(key)
        return picture

    def put(self, key: str, picture: Picture) -> bool:
        """Keep a picture; False when it is larger than one picture may be."""
        if len(picture.body) > self.max_picture or len(picture.body) > self.max_bytes:
            return False
        old = self._items.pop(key, None)
        if old is not None:
            self.size -= len(old.body)
        self._items[key] = picture
        self.size += len(picture.body)
        while self.size > self.max_bytes:
            _, dropped = self._items.popitem(last=False)
            self.size -= len(dropped.body)
        return True

    def clear(self) -> None:
        """Forget every picture."""
        self._items.clear()
        self.size = 0
