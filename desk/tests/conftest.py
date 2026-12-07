"""Fixtures for the desktop app: the Bridge harness plus NiceGUI's simulated user.

Tests drive the app from outside: State goes in through the in-memory broker, time moves on the
fake clock, and assertions are about what the simulated user sees and what comes out on MQTT.
"""

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

import pytest
from desk_harness import settle, simulate
from harness import FakeClock, FakeMqttClient, InMemoryBroker

from heads_down_desk.app import DeskApp
from heads_down_desk.ui import install

if TYPE_CHECKING:
    from nicegui.testing.user import User

DESK_ID = "desk-under-test"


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


@pytest.fixture
def desk(broker: InMemoryBroker, clock: FakeClock) -> DeskApp:
    return DeskApp(broker.client(DESK_ID, persistent=True), clock)


@pytest.fixture
async def user(desk: DeskApp) -> AsyncIterator[User]:
    """The simulated user, with the app open and connected to the in-memory broker."""
    async with simulate(lambda: install(desk)) as simulated:
        await simulated.open("/")
        await settle()
        yield simulated
