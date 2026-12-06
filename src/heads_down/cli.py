"""The `heads-down` command: load the config, read the keychain and run the Bridge."""

import argparse
import asyncio
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from heads_down import agent
from heads_down.bridge import Bridge, Clock, MqttClient, SystemClock, Will
from heads_down.config import Config, SecretsProvider, load_config
from heads_down.errors import ConfigError
from heads_down.mqtt import build_client
from heads_down.secrets import KeychainSecrets
from heads_down.tasknotes import HttpTaskNotesApi, TaskNotesApi
from heads_down.webhook import listen_webhooks

if TYPE_CHECKING:
    from contextlib import AbstractAsyncContextManager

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


def _real_tasknotes(config: Config) -> TaskNotesApi:
    return HttpTaskNotesApi(config.tasknotes)


async def serve[C: MqttClient](  # noqa: PLR0913 - the listener seam is for tests
    path: Path,
    secrets: SecretsProvider,
    make_factory: Callable[[Config], ClientFactory[C]],
    clock: Clock,
    make_tasknotes: Callable[[Config], TaskNotesApi] = _real_tasknotes,
    *,
    listen: Callable[[WebhookHandler], AbstractAsyncContextManager[None]] | None = None,
) -> None:
    """Load the config and run the Bridge until cancelled.

    Args:
        path: The config file.
        secrets: Where secrets come from.
        make_factory: Builds the MQTT client factory from the loaded config.
        clock: The time source.
        make_tasknotes: Builds the TaskNotes API from the loaded config.
        listen: Serves webhooks; defaults to a loopback HTTP listener on the configured port.
    """
    config = load_config(path, secrets)
    bridge = Bridge(
        config,
        make_factory(config),
        clock,
        tasknotes=make_tasknotes(config),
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
    args_list = sys.argv[1:] if argv is None else list(argv)
    if args_list and args_list[0] in agent.COMMANDS:
        return agent.main(args_list)
    parser = argparse.ArgumentParser(
        prog="heads-down",
        description="Run the heads-down Bridge. "
        f"Other commands (macOS login agent): {', '.join(agent.COMMANDS)}.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=default_config_path(),
        help="path to the TOML config file (default: %(default)s)",
    )
    args = parser.parse_args(args_list)
    try:
        asyncio.run(serve(args.config, KeychainSecrets(), _real_client_factory, SystemClock()))
    except ConfigError as error:
        print(f"heads-down: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        pass
    return 0
