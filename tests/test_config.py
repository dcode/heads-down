from pathlib import Path

import pytest
from harness import FakeSecrets

from heads_down.config import MQTT_PASSWORD_KEY, TASKNOTES_TOKEN_KEY, load_config
from heads_down.errors import ConfigError

GOOD = """
[mqtt]
host = "broker.example.invalid"
username = "bridge"
ca_file = "{ca}"

[tasknotes]
url = "http://127.0.0.1:8080"

[vault]
path = "{vault}"
"""


@pytest.fixture
def ca_file(tmp_path: Path) -> Path:
    path = tmp_path / "ca.pem"
    path.write_text("not a real certificate")
    return path


def write(tmp_path: Path, text: str, ca: Path) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(text.replace("{ca}", str(ca)).replace("{vault}", str(tmp_path)))
    return path


def test_loads_defaults_and_secrets(tmp_path: Path, ca_file: Path) -> None:
    secrets = FakeSecrets({MQTT_PASSWORD_KEY: "mq-pass", TASKNOTES_TOKEN_KEY: "tn-token"})
    config = load_config(write(tmp_path, GOOD, ca_file), secrets)
    assert config.mqtt.host == "broker.example.invalid"
    assert config.mqtt.port == 8883
    assert config.mqtt.username == "bridge"
    assert config.mqtt.password == "mq-pass"  # noqa: S105 - fake test value
    assert config.mqtt.ca_file == ca_file
    assert config.mqtt.client_id == "heads-down-bridge"
    assert config.mqtt.keepalive_s == 15
    assert config.heartbeat_s == 10
    assert (config.poll_s, config.webhook_port) == (5, 8765)
    assert config.meeting_lead_minutes == 5
    assert config.tasknotes.url == "http://127.0.0.1:8080"
    assert config.tasknotes.token == "tn-token"  # noqa: S105 - fake test value
    assert config.vault.path == tmp_path


def test_overrides(tmp_path: Path, ca_file: Path) -> None:
    text = GOOD.replace(
        'host = "broker',
        'port = 1884\nclient_id = "x"\nkeepalive_s = 20\nhost = "broker',
    )
    text += (
        "\n[bridge]\nheartbeat_s = 3\npoll_s = 2\nwebhook_port = 9000\nmeeting_lead_minutes = 10\n"
    )
    config = load_config(write(tmp_path, text, ca_file), FakeSecrets.full())
    assert (config.mqtt.port, config.mqtt.client_id, config.mqtt.keepalive_s) == (1884, "x", 20)
    assert (config.heartbeat_s, config.poll_s, config.webhook_port) == (3, 2, 9000)
    assert config.meeting_lead_minutes == 10


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="cannot read config"):
        load_config(tmp_path / "nope.toml", FakeSecrets.full())


def test_invalid_toml(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("[mqtt")
    with pytest.raises(ConfigError, match="not valid TOML"):
        load_config(path, FakeSecrets.full())


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("[mqtt]", "[nomqtt]", r"\[mqtt\] must be a table"),
        ('host = "broker.example.invalid"', "", "mqtt.host must be a non-empty string"),
        ('host = "broker.example.invalid"', "host = 5", "mqtt.host must be a non-empty string"),
        ('username = "bridge"', "username = 5", "mqtt.username must be a non-empty string"),
        ('host = "broker', 'port = "x"\nhost = "broker', "mqtt.port must be a positive integer"),
        ('host = "broker', 'port = 0\nhost = "broker', "mqtt.port must be a positive integer"),
        ('host = "broker', 'port = true\nhost = "broker', "mqtt.port must be a positive integer"),
    ],
)
def test_invalid_values(tmp_path: Path, ca_file: Path, old: str, new: str, message: str) -> None:
    path = write(tmp_path, GOOD.replace(old, new), ca_file)
    with pytest.raises(ConfigError, match=message):
        load_config(path, FakeSecrets.full())


def test_ca_file_must_exist(tmp_path: Path) -> None:
    path = write(tmp_path, GOOD, tmp_path / "missing.pem")
    with pytest.raises(ConfigError, match=r"mqtt\.ca_file does not exist"):
        load_config(path, FakeSecrets.full())


def test_paths_expand_home(tmp_path: Path, ca_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    text = GOOD.replace("{ca}", "~/ca.pem").replace("{vault}", "~")
    path = tmp_path / "config.toml"
    path.write_text(text)
    config = load_config(path, FakeSecrets.full())
    assert config.mqtt.ca_file == ca_file
    assert config.vault.path == tmp_path


def test_missing_section(tmp_path: Path, ca_file: Path) -> None:
    text = GOOD.split("[tasknotes]", maxsplit=1)[0]
    with pytest.raises(ConfigError, match=r"\[tasknotes\] must be a table"):
        load_config(write(tmp_path, text, ca_file), FakeSecrets.full())


def test_heartbeat_must_be_positive(tmp_path: Path, ca_file: Path) -> None:
    text = GOOD + "\n[bridge]\nheartbeat_s = 0\n"
    with pytest.raises(ConfigError, match=r"bridge\.heartbeat_s must be a positive integer"):
        load_config(write(tmp_path, text, ca_file), FakeSecrets.full())


@pytest.mark.parametrize("missing", [MQTT_PASSWORD_KEY, TASKNOTES_TOKEN_KEY])
def test_missing_secret_names_the_entry_not_a_value(
    tmp_path: Path, ca_file: Path, missing: str
) -> None:
    secrets = FakeSecrets.full()
    secrets.values.pop(missing)
    with pytest.raises(ConfigError, match=f"keychain has no entry {missing!r}"):
        load_config(write(tmp_path, GOOD, ca_file), secrets)


def test_bridge_section_must_be_a_table(tmp_path: Path, ca_file: Path) -> None:
    text = GOOD + "\n[bridge]\n"
    path = write(tmp_path, "bridge = 1\n" + text.replace("\n[bridge]\n", ""), ca_file)
    with pytest.raises(ConfigError, match=r"\[bridge\] must be a table"):
        load_config(path, FakeSecrets.full())


def test_the_shipped_example_config_loads(tmp_path: Path, ca_file: Path) -> None:
    example = Path(__file__).parent.parent / "config.example.toml"
    text = example.read_text().replace("~/.config/heads-down/ca.pem", str(ca_file))
    path = tmp_path / "config.toml"
    path.write_text(text)
    config = load_config(path, FakeSecrets.full())
    assert config.mqtt.host == "broker.example.invalid"


def test_vault_agenda_settings(tmp_path: Path, ca_file: Path) -> None:
    defaults = load_config(write(tmp_path, GOOD, ca_file), FakeSecrets.full()).vault
    assert (defaults.meeting_tag, defaults.default_meeting_minutes) == ("meeting", 30)
    assert (defaults.daily_note_folder, defaults.daily_note_format) == (None, None)

    text = GOOD + (
        'meeting_tag = "sync"\ndefault_meeting_minutes = 45\n'
        'daily_note_folder = "Journal"\ndaily_note_format = "YYYY/MMM/YYYY-MM-DD"\n'
    )
    vault = load_config(write(tmp_path, text, ca_file), FakeSecrets.full()).vault
    assert (vault.meeting_tag, vault.default_meeting_minutes) == ("sync", 45)
    assert (vault.daily_note_folder, vault.daily_note_format) == ("Journal", "YYYY/MMM/YYYY-MM-DD")


def test_the_retired_daily_note_path_setting_is_refused(tmp_path: Path, ca_file: Path) -> None:
    text = GOOD + 'daily_note_path = "Daily/YYYY-MM-DD.md"\n'
    with pytest.raises(ConfigError, match=r"daily_note_folder and vault\.daily_note_format"):
        load_config(write(tmp_path, text, ca_file), FakeSecrets.full())


def test_vault_agenda_settings_are_validated(tmp_path: Path, ca_file: Path) -> None:
    with pytest.raises(ConfigError, match=r"vault\.meeting_tag"):
        load_config(write(tmp_path, GOOD + 'meeting_tag = ""\n', ca_file), FakeSecrets.full())


def test_break_settings_default_and_can_be_set(tmp_path: Path, ca_file: Path) -> None:
    defaults = load_config(write(tmp_path, GOOD, ca_file), FakeSecrets.full())
    assert (defaults.break_minutes, defaults.allow_skip_break) == (5, False)

    text = GOOD + "\n[bridge]\nbreak_minutes = 10\nallow_skip_break = true\n"
    config = load_config(write(tmp_path, text, ca_file), FakeSecrets.full())
    assert (config.break_minutes, config.allow_skip_break) == (10, True)


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("allow_skip_break = 1", r"bridge\.allow_skip_break must be true or false"),
        ("break_minutes = 0", r"bridge\.break_minutes must be a positive integer"),
    ],
)
def test_break_settings_are_validated(
    tmp_path: Path, ca_file: Path, line: str, message: str
) -> None:
    text = GOOD + f"\n[bridge]\n{line}\n"
    with pytest.raises(ConfigError, match=message):
        load_config(write(tmp_path, text, ca_file), FakeSecrets.full())
