"""Fixtures for the desktop app: the Bridge harness plus NiceGUI's simulated user.

Tests drive the app from outside: State goes in through the in-memory broker, time moves on the
fake clock, and assertions are about what the simulated user sees and what comes out on MQTT.
"""

import time
from collections.abc import AsyncIterator, Iterator
from typing import TYPE_CHECKING

import pytest
from desk_harness import DESK_ID, FlakyConnection, open_app
from harness import FakeClock, FakeMqttClient, InMemoryBroker

from heads_down_desk.app import DeskApp

if TYPE_CHECKING:
    from pathlib import Path

    from nicegui.testing.user import User


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def broker() -> InMemoryBroker:
    return InMemoryBroker()


@pytest.fixture
async def bridge(broker: InMemoryBroker) -> FakeMqttClient:
    """Stands in for the Bridge: publishes State and reads Commands."""
    client = broker.client("bridge")
    await client.connect()
    return client


@pytest.fixture(autouse=True)
def local_time_is_utc(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Pin the local time zone, so clock and date text are predictable."""
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.fixture
def connection(broker: InMemoryBroker) -> FlakyConnection:
    """The app's own MQTT connection, which a test can lose."""
    return FlakyConnection(broker.client(DESK_ID, persistent=True))


@pytest.fixture
def saved(tmp_path: Path) -> Path:
    """Where the app keeps its countdown and unsent Finished messages between runs."""
    return tmp_path / "desk-countdown.json"


@pytest.fixture
def desk(connection: FlakyConnection, clock: FakeClock, saved: Path) -> DeskApp:
    return DeskApp(connection, clock, saved=saved)


@pytest.fixture
async def user(desk: DeskApp) -> AsyncIterator[User]:
    """The simulated user, with the app open and connected to the in-memory broker."""
    async with open_app(desk) as simulated:
        yield simulated
