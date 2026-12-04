"""Wake-on-LAN: parsing a MAC address and the magic packet (no Home Assistant needed)."""

from __future__ import annotations

import asyncio
import socket

import pytest

from custom_components.kodi_remote.lib.wol import magic_packet, parse_mac, send_magic_packet

MAC = bytes.fromhex("020000000001")  # a locally administered address, not a real device


@pytest.mark.parametrize(
    "text",
    [
        "02:00:00:00:00:01",
        "02-00-00-00-00-01",
        "020000000001",
        "0200.0000.0001",
        " 02:00:00:00:00:01 ",
        "02:00:00:00:00:01".upper(),
    ],
)
def test_parse_mac_accepts_the_usual_spellings(text) -> None:
    assert parse_mac(text) == MAC


@pytest.mark.parametrize(
    "text",
    [
        "",
        "02:00:00:00:00",
        "02:00:00:00:00:01:02",
        "zz:00:00:00:00:01",
        "02:00:00:00:00:0",
        None,
        5,
    ],
)
def test_parse_mac_refuses_the_rest(text) -> None:
    assert parse_mac(text) is None


def test_the_magic_packet_is_six_ff_and_sixteen_copies() -> None:
    packet = magic_packet(MAC)
    assert len(packet) == 102
    assert packet[:6] == b"\xff" * 6
    assert packet[6:] == MAC * 16


async def test_the_packet_is_sent_over_udp(socket_enabled) -> None:
    server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server.bind(("127.0.0.1", 0))
    server.settimeout(0)
    port = server.getsockname()[1]
    await send_magic_packet(MAC, "127.0.0.1", port)
    loop = asyncio.get_running_loop()
    data = await asyncio.wait_for(loop.sock_recv(server, 512), 2)
    server.close()
    assert data == magic_packet(MAC)
