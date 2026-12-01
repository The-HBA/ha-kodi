"""Run the simulator by hand: `python -m tools.kodi_sim --fixtures tests/fixtures/kodi21`."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
from pathlib import Path

from .sim import DEFAULT_FIXTURES, KodiSim


async def run(args: argparse.Namespace) -> None:
    sim = KodiSim(
        args.fixtures,
        host=args.host,
        port=args.port,
        websocket=args.ws_port is not None,
        ws_port=args.ws_port or 0,
        username=args.user,
        password=args.password,
    )
    async with sim:
        print(
            f"Kodi simulator: {sim.url}/jsonrpc  login {sim.username} / {sim.password}", flush=True
        )
        if sim.websocket:
            print(f"websocket:      {sim.ws_url}", flush=True)
        await asyncio.Event().wait()


def main() -> None:
    parser = argparse.ArgumentParser(description="A simulated Kodi box answering from a recording.")
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES, help="recording folder")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080, help="HTTP port (0: any free port)")
    parser.add_argument("--ws-port", type=int, help="turn the websocket on, on this port")
    parser.add_argument("--user", default="user-1")
    parser.add_argument("--password", default="secret-removed")
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
