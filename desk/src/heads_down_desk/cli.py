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
from heads_down_desk.window import DeskWindow, window_args

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Sequence

    from heads_down.bridge import Incoming, MqttClient
    from heads_down.config import MqttConfig, SecretsProvider

    type Start = Callable[[DeskApp, DeskWindow, dict[str, Any]], None]

LOOPBACK = "127.0.0.1"
TITLE = "heads-down"
WINDOW_FILE = "desk-window.json"
"""Where the window's size, position and always-on-top are kept: beside the settings file."""
SAVED_FILE = "desk-countdown.json"
"""Where the countdown in progress and unsent Finished messages are kept: beside the settings."""


def free_port() -> int:
    """Return a TCP port that is free on the loopback interface right now."""
    with socket.socket() as probe:
        probe.bind((LOOPBACK, 0))
        return probe.getsockname()[1]


class LazyClient:
    """An MQTT client that is built when first used, inside the running event loop.

    `aiomqtt.Client` binds itself to the running event loop when it is created, and there is
    none until NiceGUI starts. Every use happens in the app's tasks, so building on first use
    builds it in NiceGUI's loop.
    """

    def __init__(self, build: Callable[[], MqttClient]) -> None:
        """Remember how to build the client, without building it yet."""
        self._build = build
        self._client: MqttClient | None = None

    def _get(self) -> MqttClient:
        if self._client is None:
            self._client = self._build()
        return self._client

    async def connect(self) -> None:
        """Connect to the broker."""
        await self._get().connect()

    async def disconnect(self) -> None:
        """Disconnect cleanly."""
        await self._get().disconnect()

    async def subscribe(self, topic_filter: str, qos: int = 0) -> None:
        """Subscribe to a topic filter."""
        await self._get().subscribe(topic_filter, qos)

    async def publish(
        self, topic: str, payload: str, qos: int = 0, *, retain: bool = False
    ) -> None:
        """Publish a message."""
        await self._get().publish(topic, payload, qos, retain=retain)

    def messages(self) -> AsyncIterator[Incoming]:
        """Yield each message received on the subscriptions, until the client disconnects."""
        return self._get().messages()


def window_options(port: int, window: DeskWindow) -> dict[str, Any]:
    """Return the `ui.run` options: a native window served from loopback only, at its last size."""
    return {
        "host": LOOPBACK,
        "port": port,
        "native": True,
        "reload": False,
        "title": TITLE,
        "window_size": window.size,
        "show_welcome_message": False,
    }


def open_window(  # pragma: no cover - opens a native window
    desk: DeskApp, window: DeskWindow, options: dict[str, Any]
) -> None:
    """Build the page for `desk` and run NiceGUI until the window closes.

    The window process reports moves and resizes, which `window` remembers, and applies the
    always-on-top choice made on the page.
    """
    from nicegui import app, ui  # noqa: PLC0415 - NiceGUI is only needed once a window opens

    from heads_down_desk.ui import install  # noqa: PLC0415 - see above

    def apply_on_top(on_top: bool) -> None:  # noqa: FBT001 - a plain callback
        if app.native.main_window is not None:
            # NiceGUI's stand-in proxy, used only without pywebview, lacks the method.
            app.native.main_window.set_always_on_top(on_top)  # ty: ignore[missing-union-attribute]

    window.watch_on_top(apply_on_top)
    app.native.window_args.update(window_args(window))
    app.native.on("resized", lambda e: window.resized(e.args["width"], e.args["height"]))
    app.native.on("moved", lambda e: window.moved(e.args["x"], e.args["y"]))
    ui.run(install(desk, window), **options)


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
        make_client: Builds the MQTT client from the broker settings; called on first use,
            inside the running event loop.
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
    window = DeskWindow(args.config.with_name(WINDOW_FILE))
    start(
        DeskApp(
            LazyClient(lambda: make_client(config.mqtt)),
            SystemClock(),
            saved=args.config.with_name(SAVED_FILE),
        ),
        window,
        window_options(free_port(), window),
    )
    return 0
