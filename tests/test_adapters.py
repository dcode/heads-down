import ssl
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self

import pytest

from heads_down import mqtt, secrets
from heads_down.bridge import Will
from heads_down.config import KEYCHAIN_SERVICE, Config, MqttConfig, TaskNotesConfig, VaultConfig


class FakeAio:
    """Stands in for `aiomqtt.Client`, recording how it was built and used."""

    instances: list[FakeAio] = []  # noqa: RUF012 - test double

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.calls: list[tuple[Any, ...]] = []
        FakeAio.instances.append(self)

    @property
    def messages(self) -> AsyncIterator[SimpleNamespace]:
        async def generate() -> AsyncIterator[SimpleNamespace]:
            yield SimpleNamespace(topic="a/b", payload=b"hi")
            yield SimpleNamespace(topic="a/c", payload=None)

        return generate()

    async def __aenter__(self) -> Self:
        self.calls.append(("enter",))
        return self

    async def __aexit__(self, *args: object) -> None:
        self.calls.append(("exit",))

    async def subscribe(self, topic: str, qos: int) -> None:
        self.calls.append(("subscribe", topic, qos))

    async def publish(self, topic: str, payload: str, qos: int, *, retain: bool) -> None:
        self.calls.append(("publish", topic, payload, qos, retain))


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config(
        mqtt=MqttConfig(
            host="broker.example.invalid",
            port=8883,
            username="bridge",
            password="fake",  # noqa: S106 - fake test value
            ca_file=tmp_path / "ca.pem",
            client_id="cid",
            keepalive_s=15,
        ),
        tasknotes=TaskNotesConfig(url="http://127.0.0.1:8080", token="fake"),  # noqa: S106
        vault=VaultConfig(path=tmp_path),
        heartbeat_s=10,
    )


async def test_aiomqtt_client_is_built_for_tls_with_the_ca_file_and_a_persistent_session(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    FakeAio.instances.clear()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    seen: list[str] = []

    def fake_context(*, cafile: str) -> ssl.SSLContext:
        seen.append(cafile)
        return context

    monkeypatch.setattr(mqtt.aiomqtt, "Client", FakeAio)
    monkeypatch.setattr(mqtt.ssl, "create_default_context", fake_context)

    client = mqtt.build_client(config.mqtt, Will("t/bridge", "offline", 1, retain=True))

    assert seen == [str(config.mqtt.ca_file)]
    kwargs = FakeAio.instances[0].kwargs
    assert kwargs["hostname"] == "broker.example.invalid"
    assert kwargs["port"] == 8883
    assert kwargs["username"] == "bridge"
    assert kwargs["password"] == "fake"  # noqa: S105
    assert kwargs["identifier"] == "cid"
    assert kwargs["keepalive"] == 15
    assert kwargs["clean_session"] is False
    assert kwargs["tls_context"] is context
    will = kwargs["will"]
    assert (will.topic, will.payload, will.qos, will.retain) == ("t/bridge", "offline", 1, True)

    await client.connect()
    await client.subscribe("a/b", 1)
    await client.publish("a/b", "hi", 1, retain=True)
    await client.disconnect()
    assert FakeAio.instances[0].calls == [
        ("enter",),
        ("subscribe", "a/b", 1),
        ("publish", "a/b", "hi", 1, True),
        ("exit",),
    ]


async def test_aiomqtt_client_yields_received_messages_as_topic_and_bytes(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mqtt.aiomqtt, "Client", FakeAio)
    monkeypatch.setattr(mqtt.ssl, "create_default_context", lambda **_: object())

    client = mqtt.build_client(config.mqtt, Will("t/bridge", "offline", 1, retain=True))

    assert [(m.topic, m.payload) async for m in client.messages()] == [
        ("a/b", b"hi"),
        ("a/c", b""),
    ]


def test_aiomqtt_client_can_be_built_without_a_last_will(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    FakeAio.instances.clear()
    monkeypatch.setattr(mqtt.aiomqtt, "Client", FakeAio)
    monkeypatch.setattr(mqtt.ssl, "create_default_context", lambda **_: object())

    mqtt.build_client(config.mqtt)

    assert FakeAio.instances[0].kwargs["will"] is None
    assert FakeAio.instances[0].kwargs["clean_session"] is False


def test_keychain_secrets_read_the_heads_down_service(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[tuple[str, str]] = []

    def fake_get(service: str, name: str) -> str | None:
        asked.append((service, name))
        return "value"

    monkeypatch.setattr(secrets.keyring, "get_password", fake_get)
    assert secrets.KeychainSecrets().get("mqtt-password") == "value"
    assert asked == [(KEYCHAIN_SERVICE, "mqtt-password")]
