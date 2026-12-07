"""The `heads-down-desk` command: load the settings, read the keychain and open the window."""

import argparse
import socket
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from heads_down.bridge import SystemClock
from heads_down.errors import ConfigError
from heads_down.mqtt import build_client
from heads_down.secrets import KeychainSecrets
from heads_down_desk.app import DeskApp
from heads_down_desk.config import default_config_path, load_desk_config

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from heads_down.bridge import MqttClient
    from heads_down.config import MqttConfig, SecretsProvider

    type Start = Callable[[DeskApp, dict[str, Any]], None]

LOOPBACK = "127.0.0.1"
TITLE = "heads-down"
CANVAS = (1024, 600)


def free_port() -> int:
    """Return a TCP port that is free on the loopback interface right now."""
    with socket.socket() as probe:
        probe.bind((LOOPBACK, 0))
        return probe.getsockname()[1]


def window_options(port: int) -> dict[str, Any]:
    """Return the `ui.run` options: a native window served from loopback only."""
    return {
        "host": LOOPBACK,
        "port": port,
        "native": True,
        "reload": False,
        "title": TITLE,
        "window_size": CANVAS,
        "show_welcome_message": False,
    }


def open_window(desk: DeskApp, options: dict[str, Any]) -> None:  # pragma: no cover - a window
    """Build the page for `desk` and run NiceGUI until the window closes."""
    from nicegui import ui  # noqa: PLC0415 - NiceGUI is only needed once a window opens

    from heads_down_desk.ui import install  # noqa: PLC0415 - see above

    ui.run(install(desk), **options)


def main(
    argv: Sequence[str] | None = None,
    *,
    secrets: SecretsProvider | None = None,
    make_client: Callable[[MqttConfig], MqttClient] = build_client,
    start: Start = open_window,
) -> int:
    """Run the desktop display.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.
        secrets: Where secrets come from; defaults to the keychain.
        make_client: Builds the MQTT client from the broker settings.
        start: Opens the window and runs until it closes.

    Returns:
        The process exit code: 0 once the window closes, 2 for a configuration problem.
    """
    parser = argparse.ArgumentParser(
        prog="heads-down-desk", description="Show the heads-down display in a desktop window."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=default_config_path(),
        help="path to the TOML settings file (default: %(default)s)",
    )
    args = parser.parse_args(sys.argv[1:] if argv is None else list(argv))
    try:
        config = load_desk_config(args.config, secrets or KeychainSecrets())
    except ConfigError as error:
        print(f"heads-down-desk: {error}", file=sys.stderr)
        return 2
    start(DeskApp(make_client(config.mqtt), SystemClock()), window_options(free_port()))
    return 0
