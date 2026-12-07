"""The desktop display: a second display on the Bridge contract, independent of any window.

`DeskApp` owns the MQTT session and the clock. It feeds each State into the `Display` rules,
re-derives the `Screen` once a second so countdowns run locally, and tells whoever watches it.
Commands go out with the contract's QoS and retain rules. The MQTT client and the clock are
injected, so tests drive it through the Bridge harness.
"""

import asyncio
import logging
from typing import TYPE_CHECKING

from heads_down.contract import (
    COMMAND_TOPIC,
    STATE_TOPIC,
    Command,
    CommandName,
    ContractError,
    parse_state,
)
from heads_down_desk.display import Display, Screen

if TYPE_CHECKING:
    from collections.abc import Callable

    from heads_down.bridge import Clock, MqttClient

log = logging.getLogger(__name__)

TICK_S = 1
"""How often the Screen is re-derived, so a countdown moves on without a message."""


class DeskApp:
    """Connects to the broker, follows the State and sends the user's Commands."""

    def __init__(self, client: MqttClient, clock: Clock) -> None:
        """Create the app.

        Args:
            client: An unconnected MQTT client with the app's own persistent session.
            clock: The time source.
        """
        self._client = client
        self._clock = clock
        self._display = Display()
        self._watchers: list[Callable[[Screen], None]] = []

    def screen(self) -> Screen:
        """Return what to show now."""
        return self._display.screen(self._clock.now())

    def watch(self, watcher: Callable[[Screen], None]) -> None:
        """Call `watcher` with the Screen now and whenever it may have changed."""
        self._watchers.append(watcher)
        watcher(self.screen())

    async def run(self) -> None:
        """Connect, follow the State and keep the Screen current until cancelled."""
        await self._client.connect()
        try:
            await self._client.subscribe(STATE_TOPIC.name, STATE_TOPIC.qos)
            async with asyncio.TaskGroup() as group:
                group.create_task(self._receive())
                group.create_task(self._tick())
        finally:
            await self._client.disconnect()

    def turn(self, step: int) -> None:
        """Move between the idle Pages, `step` Pages forward or back."""
        self._display.turn(step)
        self._show()

    async def send(self, command: CommandName, task_id: str | None = None) -> None:
        """Publish a Command for the Bridge.

        Args:
            command: The Command.
            task_id: The Task to start, for `start_pomodoro` only.
        """
        await self._client.publish(
            COMMAND_TOPIC.name,
            Command(command, self._clock.now(), task_id).to_json(),
            COMMAND_TOPIC.qos,
            retain=COMMAND_TOPIC.retain,
        )

    async def _receive(self) -> None:
        async for message in self._client.messages():
            try:
                state = parse_state(message.payload)
            except ContractError as error:
                log.warning("ignoring a State that breaks the contract: %s", error)
                continue
            self._display.apply(state)
            self._show()

    async def _tick(self) -> None:
        while True:
            await self._clock.sleep(TICK_S)
            self._show()

    def _show(self) -> None:
        screen = self.screen()
        for watcher in self._watchers:
            watcher(screen)
