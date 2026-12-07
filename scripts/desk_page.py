#!/usr/bin/env python3
"""Serve the desktop app's page to a browser instead of a native window, for screenshots.

`scripts/screenshots.py` runs this in the project's environment and points a headless browser at
it. It is the real `heads-down-desk` (settings, MQTT client, display rules and page), started the
same way, with two differences: the page is served on a given loopback port with no window, and
any keychain lookup returns a throwaway password, which the fake broker accepts.

Usage::

    uv run python scripts/desk_page.py --port 8790 --config /tmp/desk.toml
"""

import argparse
import sys
from typing import TYPE_CHECKING, Any

from heads_down_desk.cli import main

if TYPE_CHECKING:
    from collections.abc import Callable

    from heads_down_desk.app import DeskApp
    from heads_down_desk.window import DeskWindow


class AnyPassword:
    """A keychain stand-in: the fake broker takes any password."""

    def get(self, name: str) -> str | None:  # noqa: ARG002 - every entry gets the same answer
        """Return the throwaway password, whatever the entry."""
        return "screenshots"


def serve_on(port: int) -> Callable[[DeskApp, DeskWindow, dict[str, Any]], None]:
    """Return a `start` for `heads_down_desk.cli.main` that serves the page on `port`."""

    def start(desk: DeskApp, window: DeskWindow, options: dict[str, Any]) -> None:
        from nicegui import ui  # noqa: PLC0415 - as in cli.open_window

        from heads_down_desk.ui import install  # noqa: PLC0415 - as in cli.open_window

        served = {key: value for key, value in options.items() if key != "window_size"}
        served |= {"port": port, "native": False, "show": False}
        ui.run(install(desk, window), **served)

    return start


def run(argv: list[str]) -> int:
    """Parse `--port`, hand the rest to the app's own command line and serve until stopped."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, required=True, help="loopback port for the page")
    ours, rest = parser.parse_known_args(argv)
    return main(rest, secrets=AnyPassword(), start=serve_on(ours.port))


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
