"""Wake-on-LAN: parse a MAC address, build the magic packet, send it (no Home Assistant imports)."""

from __future__ import annotations

import asyncio
import re
from typing import Any, Final

DEFAULT_BROADCAST: Final = "255.255.255.255"
DEFAULT_PORT: Final = 9
_HEX: Final = re.compile(r"[0-9a-f]{12}")


def parse_mac(text: Any) -> bytes | None:
    """Return the six bytes of a MAC address, or None when ``text`` is not one.

    Accepted: ``aa:bb:cc:dd:ee:ff``, ``aa-bb-..``, ``aabb.ccdd.eeff`` and ``aabbccddeeff``.
    """
    if not isinstance(text, str):
        return None
    cleaned = re.sub(r"[\s:.-]", "", text).casefold()
    return bytes.fromhex(cleaned) if _HEX.fullmatch(cleaned) else None


def magic_packet(mac: bytes) -> bytes:
    """Six 0xFF bytes followed by the MAC address sixteen times."""
    return b"\xff" * 6 + mac * 16


async def send_magic_packet(
    mac: bytes, broadcast: str = DEFAULT_BROADCAST, port: int = DEFAULT_PORT
) -> None:
    """Broadcast one magic packet over UDP; raises OSError when the network refuses it."""
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(
        asyncio.DatagramProtocol, remote_addr=(broadcast, port), allow_broadcast=True
    )
    try:
        transport.sendto(magic_packet(mac))
    finally:
        transport.close()
