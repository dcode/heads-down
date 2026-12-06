import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from harness import FakeClock, FakeMqttClient, FakeSecrets, FakeTaskNotes, InMemoryBroker, Message

from heads_down import cli
from heads_down.bridge import SystemClock, Will
from heads_down.config import Config, MqttConfig, load_config
from heads_down.contract import BRIDGE_ONLINE, BRIDGE_TOPIC
from heads_down.tasknotes import HttpTaskNotesApi

if TYPE_CHECKING:
    from heads_down.webhook import WebhookHandler

CONFIG = """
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
def config_file(tmp_path: Path) -> Path:
    ca = tmp_path / "ca.pem"
    ca.write_text("x")
    path = tmp_path / "config.toml"
    path.write_text(CONFIG.replace("{ca}", str(ca)).replace("{vault}", str(tmp_path)))
    return path


def test_default_config_path_follows_xdg(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert cli.default_config_path() == tmp_path / "heads-down" / "config.toml"


def test_default_config_path_falls_back_to_dot_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert cli.default_config_path() == tmp_path / ".config" / "heads-down" / "config.toml"


async def test_serve_connects_with_the_keychain_secrets_and_publishes_online(
    config_file: Path, broker: InMemoryBroker, clock: FakeClock, tasknotes: FakeTaskNotes
) -> None:
    @asynccontextmanager
    async def listen(handler: WebhookHandler) -> AsyncGenerator[None]:
        yield

    built: list[Config] = []

    def make_factory(config: Config) -> cli.ClientFactory[FakeMqttClient]:
        built.append(config)

        def factory(will: Will) -> FakeMqttClient:
            message = Message(will.topic, will.payload.encode(), will.qos, retain=will.retain)
            return broker.client(config.mqtt.client_id, persistent=True, will=message)

        return factory

    task = asyncio.create_task(
        cli.serve(
            config_file,
            FakeSecrets.full(),
            make_factory,
            clock,
            lambda _: tasknotes,
            listen=listen,
        )
    )
    for _ in range(5):
        await asyncio.sleep(0)
    assert broker.retained[BRIDGE_TOPIC.name].payload == BRIDGE_ONLINE.encode()
    assert tasknotes.calls_to("POST", "/api/tasks/query")
    assert built[0].mqtt.password == "fake-mqtt-password"  # noqa: S105
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


def test_main_reports_a_config_error_without_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["--config", str(tmp_path / "missing.toml")]) == 2
    assert "cannot read config file" in capsys.readouterr().err


def test_main_runs_the_bridge_until_interrupted(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Path] = []

    async def fake_serve(path: Path, *args: object) -> None:
        seen.append(path)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "serve", fake_serve)
    assert cli.main(["--config", str(config_file)]) == 0
    assert seen == [config_file]


async def test_system_clock_reports_utc_and_sleeps() -> None:
    clock = SystemClock()
    assert clock.now().utcoffset() == timedelta(0)
    await clock.sleep(0)


def test_real_client_factory_builds_a_tls_client(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[tuple[str, str]] = []

    def fake_build(mqtt: MqttConfig, will: Will) -> str:
        built.append((mqtt.host, will.payload))
        return "client"

    monkeypatch.setattr(cli, "build_client", fake_build)
    config = load_config(config_file, FakeSecrets.full())
    factory = cli._real_client_factory(config)  # noqa: SLF001 - wiring under test
    assert factory(Will("t", "offline", 1, retain=True)) == "client"
    assert built == [("broker.example.invalid", "offline")]


def test_real_tasknotes_uses_the_configured_url_and_token(config_file: Path) -> None:
    config = load_config(config_file, FakeSecrets.full())
    assert isinstance(cli._real_tasknotes(config), HttpTaskNotesApi)  # noqa: SLF001
