"""Bridge configuration: a TOML file for settings and the keychain for secrets.

The file never holds a secret. The MQTT password and the TaskNotes token are read through a
`SecretsProvider`, which is the keychain in production and a fake in tests. Error messages name
the setting or keychain entry that is wrong and never include a secret value.
"""

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from heads_down.contract import HEARTBEAT_S, KEEPALIVE_S
from heads_down.errors import ConfigError

KEYCHAIN_SERVICE = "heads-down"
MQTT_PASSWORD_KEY = "mqtt-password"  # noqa: S105 - the name of a keychain entry, not a secret
TASKNOTES_TOKEN_KEY = "tasknotes-token"  # noqa: S105 - the name of a keychain entry, not a secret

DEFAULT_PORT = 8883
DEFAULT_CLIENT_ID = "heads-down-bridge"
DEFAULT_POLL_S = 5
DEFAULT_WEBHOOK_PORT = 8765
DEFAULT_BREAK_MINUTES = 5
DEFAULT_MEETING_TAG = "meeting"
DEFAULT_MEETING_MINUTES = 30
DEFAULT_MEETING_LEAD_MINUTES = 5


class SecretsProvider(Protocol):
    """Where secrets come from."""

    def get(self, name: str) -> str | None:
        """Return the secret stored under `name`, or None if there is none."""
        ...


@dataclass(frozen=True, slots=True)
class MqttConfig:
    """How to reach the broker.

    Attributes:
        host: Broker host name.
        port: Broker TLS port.
        username: MQTT user name.
        password: MQTT password, from the keychain.
        ca_file: CA certificate that signed the broker's certificate.
        client_id: Stable client id (the Bridge keeps a persistent session under it).
        keepalive_s: MQTT keepalive in seconds.
    """

    host: str
    port: int
    username: str
    password: str
    ca_file: Path
    client_id: str
    keepalive_s: int


@dataclass(frozen=True, slots=True)
class TaskNotesConfig:
    """How to reach the TaskNotes HTTP API.

    Attributes:
        url: Base URL, normally on localhost.
        token: Bearer token, from the keychain.
    """

    url: str
    token: str


@dataclass(frozen=True, slots=True)
class VaultConfig:
    """Where the Obsidian vault is.

    Attributes:
        path: The vault's root directory.
        meeting_tag: The tag that marks a note as a Meeting.
        default_meeting_minutes: How long a Meeting with no `end` lasts.
        daily_note_folder: The daily notes' folder, relative to the vault, as in Obsidian's
            settings. With `daily_note_format`, it overrides what Obsidian's settings say; when
            only the format is set, the folder is the vault's root.
        daily_note_format: The daily note's name as a Moment.js format, such as
            `YYYY/MMM/YYYY-MM-DD`. When neither is set, the Bridge follows Periodic Notes (if it
            handles daily notes) or Obsidian's Daily notes setting.
    """

    path: Path
    meeting_tag: str = DEFAULT_MEETING_TAG
    default_meeting_minutes: int = DEFAULT_MEETING_MINUTES
    daily_note_folder: str | None = None
    daily_note_format: str | None = None


@dataclass(frozen=True, slots=True)
class Config:
    """Everything the Bridge needs to run.

    Attributes:
        mqtt: Broker settings.
        tasknotes: TaskNotes settings.
        vault: Vault settings.
        heartbeat_s: Seconds between heartbeats.
        poll_s: Seconds between Pomodoro status polls.
        webhook_port: Local port TaskNotes webhooks are delivered to.
        break_minutes: Length of the Break the Bridge starts when a Pomodoro completes, unless
            TaskNotes reports its own Break.
        allow_skip_break: Whether a `skip_break` Command is honored (and the display offers it).
        meeting_lead_minutes: How long before a Meeting the `meeting-soon` Mode starts.
    """

    mqtt: MqttConfig
    tasknotes: TaskNotesConfig
    vault: VaultConfig
    heartbeat_s: int
    poll_s: int = DEFAULT_POLL_S
    webhook_port: int = DEFAULT_WEBHOOK_PORT
    break_minutes: int = DEFAULT_BREAK_MINUTES
    allow_skip_break: bool = False
    meeting_lead_minutes: int = DEFAULT_MEETING_LEAD_MINUTES


def _table(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name)
    if not isinstance(value, dict):
        msg = f"[{name}] must be a table"
        raise ConfigError(msg)
    return value


def _str(table: dict[str, Any], section: str, key: str) -> str:
    value = table.get(key)
    if not isinstance(value, str) or not value:
        msg = f"{section}.{key} must be a non-empty string"
        raise ConfigError(msg)
    return value


def _optional_str[D: str | None](
    table: dict[str, Any], section: str, key: str, default: D
) -> str | D:
    return default if key not in table else _str(table, section, key)


def _positive(table: dict[str, Any], section: str, key: str, default: int) -> int:
    value = table.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        msg = f"{section}.{key} must be a positive integer"
        raise ConfigError(msg)
    return value


def _flag(table: dict[str, Any], section: str, key: str, *, default: bool) -> bool:
    value = table.get(key, default)
    if not isinstance(value, bool):
        msg = f"{section}.{key} must be true or false"
        raise ConfigError(msg)
    return value


def _path(table: dict[str, Any], section: str, key: str) -> Path:
    return Path(_str(table, section, key)).expanduser()


def _secret(secrets: SecretsProvider, name: str) -> str:
    value = secrets.get(name)
    if not value:
        msg = f"keychain has no entry {name!r} for service {KEYCHAIN_SERVICE!r}"
        raise ConfigError(msg)
    return value


def read_toml(path: Path) -> dict[str, Any]:
    """Read a TOML config file.

    Args:
        path: The file.

    Returns:
        Its top-level table.

    Raises:
        ConfigError: If the file is unreadable or not valid TOML.
    """
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        msg = f"cannot read config file {path}: {error.strerror}"
        raise ConfigError(msg) from None
    except tomllib.TOMLDecodeError as error:
        msg = f"config file {path} is not valid TOML: {error}"
        raise ConfigError(msg) from None


def load_mqtt(
    data: dict[str, Any],
    secrets: SecretsProvider,
    *,
    default_client_id: str,
    password_key: str = MQTT_PASSWORD_KEY,
) -> MqttConfig:
    """Read the `[mqtt]` table and the broker password.

    Shared by every MQTT client in the project (the Bridge and the desktop display), so they all
    validate broker settings and report problems the same way.

    Args:
        data: The config file's top-level table.
        secrets: Where to read the password.
        default_client_id: The client id when the table does not set one.
        password_key: The keychain entry that holds the password.

    Returns:
        The broker settings.

    Raises:
        ConfigError: Naming the missing or invalid setting, the missing CA file or the missing
            keychain entry.
    """
    mqtt = _table(data, "mqtt")
    ca_file = _path(mqtt, "mqtt", "ca_file")
    if not ca_file.is_file():
        msg = f"mqtt.ca_file does not exist: {ca_file}"
        raise ConfigError(msg)
    return MqttConfig(
        host=_str(mqtt, "mqtt", "host"),
        port=_positive(mqtt, "mqtt", "port", DEFAULT_PORT),
        username=_str(mqtt, "mqtt", "username"),
        password=_secret(secrets, password_key),
        ca_file=ca_file,
        client_id=mqtt.get("client_id", default_client_id),
        keepalive_s=_positive(mqtt, "mqtt", "keepalive_s", KEEPALIVE_S),
    )


def load_config(path: Path, secrets: SecretsProvider) -> Config:
    """Read the TOML config at `path` and fetch the secrets it needs.

    Args:
        path: The config file, kept outside the repository.
        secrets: Where to read the MQTT password and the TaskNotes token.

    Returns:
        The validated configuration.

    Raises:
        ConfigError: If the file is unreadable or invalid, the CA file is missing, or a secret
            is not in the keychain.
    """
    data = read_toml(path)
    mqtt = load_mqtt(data, secrets, default_client_id=DEFAULT_CLIENT_ID)
    tasknotes = _table(data, "tasknotes")
    vault = _table(data, "vault")
    if "daily_note_path" in vault:
        msg = (
            "vault.daily_note_path is no longer read: use vault.daily_note_folder and "
            "vault.daily_note_format (a Moment.js format, as in Obsidian), or neither to follow "
            "Obsidian's settings"
        )
        raise ConfigError(msg)
    bridge = data.get("bridge", {})
    if not isinstance(bridge, dict):
        msg = "[bridge] must be a table"
        raise ConfigError(msg)

    return Config(
        mqtt=mqtt,
        tasknotes=TaskNotesConfig(
            url=_str(tasknotes, "tasknotes", "url"),
            token=_secret(secrets, TASKNOTES_TOKEN_KEY),
        ),
        vault=VaultConfig(
            path=_path(vault, "vault", "path"),
            meeting_tag=_optional_str(vault, "vault", "meeting_tag", DEFAULT_MEETING_TAG),
            default_meeting_minutes=_positive(
                vault, "vault", "default_meeting_minutes", DEFAULT_MEETING_MINUTES
            ),
            daily_note_folder=_optional_str(vault, "vault", "daily_note_folder", None),
            daily_note_format=_optional_str(vault, "vault", "daily_note_format", None),
        ),
        heartbeat_s=_positive(bridge, "bridge", "heartbeat_s", HEARTBEAT_S),
        poll_s=_positive(bridge, "bridge", "poll_s", DEFAULT_POLL_S),
        webhook_port=_positive(bridge, "bridge", "webhook_port", DEFAULT_WEBHOOK_PORT),
        break_minutes=_positive(bridge, "bridge", "break_minutes", DEFAULT_BREAK_MINUTES),
        allow_skip_break=_flag(bridge, "bridge", "allow_skip_break", default=False),
        meeting_lead_minutes=_positive(
            bridge, "bridge", "meeting_lead_minutes", DEFAULT_MEETING_LEAD_MINUTES
        ),
    )
