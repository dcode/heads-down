"""The app's settings: an `[mqtt]` table in its own file, and its password in the keychain.

The table has the Bridge's shape and is read by the Bridge's own `load_mqtt`, so problems are
reported the same way, by setting or keychain entry name and never by value. The app has its own
client id and keychain entry, so its persistent session and broker user are its own.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from heads_down.cli import default_config_path as bridge_config_path
from heads_down.config import load_mqtt, read_toml

if TYPE_CHECKING:
    from pathlib import Path

    from heads_down.config import MqttConfig, SecretsProvider

DEFAULT_CLIENT_ID = "heads-down-desk"
DESK_PASSWORD_KEY = "desk-mqtt-password"  # noqa: S105 - the name of a keychain entry, not a secret


@dataclass(frozen=True, slots=True)
class DeskConfig:
    """Everything the app needs to run.

    Attributes:
        mqtt: Broker settings, with the app's own client id and password.
    """

    mqtt: MqttConfig


def default_config_path() -> Path:
    """Return where the app's settings live by default: `desk.toml` beside the Bridge's."""
    return bridge_config_path().with_name("desk.toml")


def load_desk_config(path: Path, secrets: SecretsProvider) -> DeskConfig:
    """Read the app's settings and its MQTT password.

    Args:
        path: The settings file, kept outside the repository.
        secrets: Where to read the password (entry `desk-mqtt-password`).

    Returns:
        The validated settings.

    Raises:
        ConfigError: Naming the missing or invalid setting, or the missing keychain entry.
    """
    return DeskConfig(
        mqtt=load_mqtt(
            read_toml(path),
            secrets,
            default_client_id=DEFAULT_CLIENT_ID,
            password_key=DESK_PASSWORD_KEY,
        )
    )
