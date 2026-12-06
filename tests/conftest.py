"""Shared fixtures: the Bridge test harness."""

from pathlib import Path

import pytest
from harness import FakeClock, FakeTaskNotes, InMemoryBroker, TempVault, WebhookSender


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
