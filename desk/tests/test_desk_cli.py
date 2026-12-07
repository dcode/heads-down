"""Starting the app: settings, the keychain password and a loopback-only web server."""

import asyncio
import contextlib
import socket
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from harness import FakeSecrets, InMemoryBroker

from heads_down.errors import ConfigError
from heads_down_desk import cli
from heads_down_desk.config import (
    DEFAULT_CLIENT_ID,
    DESK_PASSWORD_KEY,
    default_config_path,
    load_desk_config,
)
from heads_down_desk.window import DeskWindow

if TYPE_CHECKING:
    from heads_down.config import MqttConfig
    from heads_down_desk.app import DeskApp

GOOD = """
[mqtt]
host = "broker.example.invalid"
username = "desk"
ca_file = "{ca}"
"""


@pytest.fixture
def ca_file(tmp_path: Path) -> Path:
    path = tmp_path / "ca.pem"
    path.write_text("not a real certificate")
    return path


def write(tmp_path: Path, text: str, ca: Path) -> Path:
    path = tmp_path / "desk.toml"
    path.write_text(text.replace("{ca}", str(ca)))
    return path


def secrets() -> FakeSecrets:
    return FakeSecrets({DESK_PASSWORD_KEY: "desk-pass"})


def test_settings_follow_the_bridge_shape_under_the_apps_own_identity(
    tmp_path: Path, ca_file: Path
):
    config = load_desk_config(write(tmp_path, GOOD, ca_file), secrets())

    assert config.mqtt.host == "broker.example.invalid"
    assert config.mqtt.port == 8883
    assert config.mqtt.username == "desk"
    assert config.mqtt.password == "desk-pass"  # noqa: S105 - fake test value
    assert config.mqtt.ca_file == ca_file
    assert config.mqtt.client_id == "heads-down-desk" == DEFAULT_CLIENT_ID


def test_a_missing_setting_is_named(tmp_path: Path, ca_file: Path):
    text = GOOD.replace('username = "desk"\n', "")
    with pytest.raises(ConfigError, match=r"mqtt\.username"):
        load_desk_config(write(tmp_path, text, ca_file), secrets())


def test_a_missing_password_names_the_keychain_entry(tmp_path: Path, ca_file: Path):
    with pytest.raises(ConfigError, match="desk-mqtt-password") as caught:
        load_desk_config(write(tmp_path, GOOD, ca_file), FakeSecrets({}))
    assert "heads-down" in str(caught.value)


def test_the_shipped_example_config_loads(tmp_path: Path, ca_file: Path):
    example = Path(__file__).parent.parent / "desk.example.toml"
    text = example.read_text().replace("~/.config/heads-down/ca.pem", str(ca_file))
    path = tmp_path / "desk.toml"
    path.write_text(text)

    assert load_desk_config(path, secrets()).mqtt.username == "desk"


def test_the_config_lives_beside_the_bridges(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert default_config_path() == tmp_path / "heads-down" / "desk.toml"


class Recorder:
    """Stands in for opening the window."""

    def __init__(self) -> None:
        self.calls: list[tuple[DeskApp, DeskWindow, dict[str, Any]]] = []

    def __call__(self, desk: DeskApp, window: DeskWindow, options: dict[str, Any]) -> None:
        self.calls.append((desk, window, options))


async def test_main_opens_the_window_on_a_free_loopback_port(tmp_path: Path, ca_file: Path):
    start = Recorder()
    built: list[MqttConfig] = []
    broker = InMemoryBroker()

    def make_client(config: MqttConfig) -> Any:
        asyncio.get_running_loop()  # raises outside a running loop, as aiomqtt.Client does
        built.append(config)
        return broker.client(config.client_id, persistent=True)

    code = cli.main(
        ["--config", str(write(tmp_path, GOOD, ca_file))],
        secrets=secrets(),
        make_client=make_client,
        start=start,
    )

    assert code == 0
    [(desk, _, options)] = start.calls
    assert built == []  # aiomqtt needs the running loop, which only NiceGUI starts
    running = asyncio.create_task(desk.run())
    await asyncio.sleep(0.01)
    running.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await running
    assert [config.client_id for config in built] == ["heads-down-desk"]
    assert options["host"] == "127.0.0.1"
    assert options["native"] is True
    assert options["reload"] is False
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", options["port"]))


def test_the_window_opens_where_it_was_left(tmp_path: Path, ca_file: Path):
    DeskWindow(tmp_path / "desk-window.json").resized(700, 438)
    start = Recorder()

    cli.main(
        ["--config", str(write(tmp_path, GOOD, ca_file))],
        secrets=secrets(),
        make_client=lambda config: InMemoryBroker().client(config.client_id),
        start=start,
    )

    [(_, window, options)] = start.calls
    assert options["window_size"] == (700, 438)
    window.moved(5, 6)
    assert DeskWindow(tmp_path / "desk-window.json").position == (5, 6)


def test_a_first_start_opens_the_full_canvas(tmp_path: Path, ca_file: Path):
    start = Recorder()

    cli.main(
        ["--config", str(write(tmp_path, GOOD, ca_file))],
        secrets=secrets(),
        make_client=lambda config: InMemoryBroker().client(config.client_id),
        start=start,
    )

    [(_, _, options)] = start.calls
    assert options["window_size"] == (1024, 628)


def test_main_reports_a_missing_setting_by_name(
    tmp_path: Path, ca_file: Path, capsys: pytest.CaptureFixture[str]
):
    start = Recorder()
    text = GOOD.replace('host = "broker.example.invalid"\n', "")

    code = cli.main(
        ["--config", str(write(tmp_path, text, ca_file))], secrets=secrets(), start=start
    )

    assert code == 2
    assert "heads-down-desk: mqtt.host must be a non-empty string" in capsys.readouterr().err
    assert start.calls == []


async def test_the_lazy_client_builds_once_on_first_use_and_passes_everything_on():
    broker = InMemoryBroker()
    bridge = broker.client("bridge")
    await bridge.connect()
    builds: list[str] = []

    def build() -> Any:
        builds.append("built")
        return broker.client("desk", persistent=True)

    client = cli.LazyClient(build)
    assert builds == []

    await client.connect()
    await client.subscribe("focus/desk/state", 1)
    await bridge.publish("focus/desk/state", "{}", 1, retain=True)
    message = await anext(aiter(client.messages()))
    await client.publish("focus/desk/command", "{}", 1, retain=False)
    await client.disconnect()

    assert builds == ["built"]
    assert message.topic == "focus/desk/state"
    assert [m.topic for m in broker.published][-1] == "focus/desk/command"
