"""The `heads-down` command: load the config, read the keychain and run the Bridge."""

import argparse
import asyncio
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from heads_down.bridge import Bridge, Clock, MqttClient, SystemClock, Will
from heads_down.config import Config, SecretsProvider, load_config
from heads_down.errors import ConfigError
from heads_down.mqtt import build_client
from heads_down.secrets import KeychainSecrets
from heads_down.tasknotes_http import HttpTaskNotes
from heads_down.webhook import listen_webhooks

if TYPE_CHECKING:
    from contextlib import AbstractAsyncContextManager

    from heads_down.pomodoro import TaskNotesApi
    from heads_down.webhook import WebhookHandler

type ClientFactory[C: MqttClient] = Callable[[Will], C]


def default_config_path() -> Path:
    """Return where the config lives by default, outside the repository."""
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "heads-down" / "config.toml"


def _real_client_factory(config: Config) -> ClientFactory[MqttClient]:
    def factory(will: Will) -> MqttClient:
        return build_client(config.mqtt, will)

    return factory


async def serve[C: MqttClient](  # noqa: PLR0913 - the two keyword-only seams are for tests
    path: Path,
    secrets: SecretsProvider,
    make_factory: Callable[[Config], ClientFactory[C]],
    clock: Clock,
    *,
    tasknotes: TaskNotesApi | None = None,
    listen: Callable[[WebhookHandler], AbstractAsyncContextManager[None]] | None = None,
) -> None:
    """Load the config and run the Bridge until cancelled.

    Args:
        path: The config file.
        secrets: Where secrets come from.
        make_factory: Builds the MQTT client factory from the loaded config.
        clock: The time source.
        tasknotes: The TaskNotes client; defaults to the real one.
        listen: Serves webhooks; defaults to a loopback HTTP listener on the configured port.
    """
    config = load_config(path, secrets)
    bridge = Bridge(
        config,
        make_factory(config),
        clock,
        tasknotes=tasknotes or HttpTaskNotes(config.tasknotes),
        listen=listen
        or (lambda handler: listen_webhooks("127.0.0.1", config.webhook_port, handler)),
    )
    await bridge.run()


def main(argv: Sequence[str] | None = None) -> int:
    """Run the Bridge.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        The process exit code: 0 after an interrupt, 2 for a configuration problem.
    """
    parser = argparse.ArgumentParser(prog="heads-down", description="Run the heads-down Bridge.")
    parser.add_argument(
        "--config",
        type=Path,
        default=default_config_path(),
        help="path to the TOML config file (default: %(default)s)",
    )
    args = parser.parse_args(argv)
    try:
        asyncio.run(serve(args.config, KeychainSecrets(), _real_client_factory, SystemClock()))
    except ConfigError as error:
        print(f"heads-down: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        pass
    return 0
