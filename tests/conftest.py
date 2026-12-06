"""Shared fixtures: the Bridge test harness."""

from pathlib import Path

import pytest
from harness import FakeClock, FakeTaskNotes, InMemoryBroker, TempVault, WebhookSender

from heads_down.config import Config, MqttConfig, TaskNotesConfig, VaultConfig


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def broker() -> InMemoryBroker:
    return InMemoryBroker()


@pytest.fixture
def tasknotes() -> FakeTaskNotes:
    return FakeTaskNotes()


@pytest.fixture
def webhooks() -> WebhookSender:
    return WebhookSender("test-secret")


@pytest.fixture
def vault(tmp_path: Path) -> TempVault:
    return TempVault(tmp_path / "vault")


@pytest.fixture
def config(vault: TempVault, tmp_path: Path) -> Config:
    return Config(
        mqtt=MqttConfig(
            host="broker.example.invalid",
            port=8883,
            username="bridge",
            password="fake",  # noqa: S106 - fake test value
            ca_file=tmp_path / "ca.pem",
            client_id="bridge-under-test",
            keepalive_s=15,
        ),
        tasknotes=TaskNotesConfig(url="http://127.0.0.1:8080", token="fake"),  # noqa: S106
        vault=VaultConfig(path=vault.root),
        heartbeat_s=10,
    )
