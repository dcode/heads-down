"""The Bridge: owns the broker session and publishes the State the display renders.

This skeleton connects, announces itself (`online`, with an `offline` last will), subscribes to
the display's messages and publishes an `idle` State plus a heartbeat on a fixed interval. The
MQTT client and the clock are injected so tests drive it through the harness.
"""

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Protocol

from heads_down.contract import (
    BRIDGE_OFFLINE,
    BRIDGE_ONLINE,
    BRIDGE_TOPIC,
    COMMAND_TOPIC,
    FINISHED_TOPIC,
    HEARTBEAT_TOPIC,
    STATE_TOPIC,
    Mode,
    State,
    TaskRef,
)
from heads_down.tasknotes import TaskNotesClient, TaskNotesError
from heads_down.vault import VaultReader

if TYPE_CHECKING:
    from collections.abc import Callable

    from heads_down.config import Config
    from heads_down.tasknotes import TaskNotesApi

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Will:
    """The message the broker publishes if the Bridge vanishes without disconnecting.

    Attributes:
        topic: Topic to publish on.
        payload: Text payload.
        qos: Delivery level.
        retain: Whether the broker retains it.
    """

    topic: str
    payload: str
    qos: int
    retain: bool


class MqttClient(Protocol):
    """The slice of an MQTT client the Bridge uses."""

    async def connect(self) -> None:
        """Connect to the broker (registering the last will given at construction)."""
        ...

    async def disconnect(self) -> None:
        """Disconnect cleanly, which discards the last will."""
        ...

    async def subscribe(self, topic_filter: str, qos: int = 0) -> None:
        """Subscribe to a topic filter."""
        ...

    async def publish(
        self, topic: str, payload: str, qos: int = 0, *, retain: bool = False
    ) -> None:
        """Publish a message."""
        ...


class Clock(Protocol):
    """Time, injectable so tests control it."""

    def now(self) -> datetime:
        """Return the current time (timezone-aware)."""
        ...

    async def sleep(self, seconds: float) -> None:
        """Suspend for `seconds`."""
        ...


class SystemClock:
    """The real clock."""

    def now(self) -> datetime:
        """Return the current UTC time."""
        return datetime.fromtimestamp(time.time(), UTC)

    async def sleep(self, seconds: float) -> None:
        """Suspend for `seconds`."""
        await asyncio.sleep(seconds)


OFFLINE_WILL = Will(BRIDGE_TOPIC.name, BRIDGE_OFFLINE, BRIDGE_TOPIC.qos, retain=BRIDGE_TOPIC.retain)


class Bridge[C: MqttClient]:
    """Connects to the broker and keeps the display's State and Link signals fresh.

    Attributes:
        client: The MQTT client, built by the factory with the `offline` last will.
    """

    def __init__(
        self,
        config: Config,
        client_factory: Callable[[Will], C],
        clock: Clock,
        *,
        tasknotes: TaskNotesApi | None = None,
    ) -> None:
        """Create a Bridge.

        Args:
            config: The loaded configuration.
            client_factory: Builds a client (persistent session, TLS, credentials) that registers
                the given last will when it connects.
            clock: The time source.
            tasknotes: The TaskNotes API; without it the idle Task list stays empty.
        """
        self._config = config
        self._clock = clock
        self._vault = VaultReader(config.vault)
        self._tasknotes = None if tasknotes is None else TaskNotesClient(tasknotes)
        self._tasks: tuple[TaskRef, ...] = ()
        self.client: C = client_factory(OFFLINE_WILL)

    async def run(self) -> None:
        """Connect, announce `online` and publish State and heartbeats until cancelled.

        A clean stop publishes `offline` itself before disconnecting, because a clean disconnect
        discards the last will.
        """
        await self.client.connect()
        try:
            await self.client.publish(
                BRIDGE_TOPIC.name, BRIDGE_ONLINE, BRIDGE_TOPIC.qos, retain=BRIDGE_TOPIC.retain
            )
            await self.client.subscribe(COMMAND_TOPIC.name, COMMAND_TOPIC.qos)
            await self.client.subscribe(FINISHED_TOPIC.name, FINISHED_TOPIC.qos)
            await self._publish_state()
            while True:
                await self._clock.sleep(self._config.heartbeat_s)
                await self.client.publish(
                    HEARTBEAT_TOPIC.name,
                    self._clock.now().isoformat(),
                    HEARTBEAT_TOPIC.qos,
                    retain=HEARTBEAT_TOPIC.retain,
                )
                await self._publish_state()
        finally:
            await self.client.publish(
                BRIDGE_TOPIC.name, BRIDGE_OFFLINE, BRIDGE_TOPIC.qos, retain=BRIDGE_TOPIC.retain
            )
            await self.client.disconnect()

    async def _publish_state(self) -> None:
        await self._refresh_tasks()
        now = self._clock.now()
        agenda = self._vault.agenda(now.astimezone().date())
        state = State(mode=Mode.IDLE, sent_at=now, agenda=agenda, tasks=self._tasks)
        await self.client.publish(
            STATE_TOPIC.name, state.to_json(), STATE_TOPIC.qos, retain=STATE_TOPIC.retain
        )

    async def _refresh_tasks(self) -> None:
        """Re-query today's Tasks; on failure keep the previous list and log the reason."""
        if self._tasknotes is None:
            return
        try:
            self._tasks = await self._tasknotes.today_tasks(self._clock.now().astimezone().date())
        except TaskNotesError as error:
            log.warning("keeping the previous Task list: %s", error)
