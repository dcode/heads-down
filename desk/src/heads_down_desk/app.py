"""The desktop display: a second display on the Bridge contract, independent of any window.

`DeskApp` owns the MQTT session and the clock. It feeds each State, heartbeat and Bridge status
into the `Display` rules, re-derives the `Screen` once a second so countdowns run and the Link is
judged locally, and tells whoever watches it. It keeps the broker connection up by itself: when
the connection is lost (a network change, or the computer sleeping) it reconnects every
`RECONNECT_S`. Commands go out with the contract's QoS and retain rules. The MQTT client and the
clock are injected, so tests drive it through the Bridge harness.
"""

import asyncio
import contextlib
import logging
from typing import TYPE_CHECKING

from aiomqtt import MqttError

from heads_down.contract import (
    BRIDGE_OFFLINE,
    BRIDGE_TOPIC,
    COMMAND_TOPIC,
    HEARTBEAT_TOPIC,
    STATE_TOPIC,
    Command,
    CommandName,
    ContractError,
    parse_state,
)
from heads_down_desk.display import NEEDS_LIVE, Display, Link, Screen

if TYPE_CHECKING:
    from collections.abc import Callable

    from heads_down.bridge import Clock, Incoming, MqttClient

log = logging.getLogger(__name__)

TICK_S = 1
"""How often the Screen is re-derived, so a countdown moves on without a message."""

RECONNECT_S = 5
"""How long to wait before connecting again after the broker connection is lost or refused."""

SUBSCRIPTIONS = (STATE_TOPIC, BRIDGE_TOPIC, HEARTBEAT_TOPIC)
"""What a display follows: the State and the two Link signals."""


class DeskApp:
    """Connects to the broker, follows the State and the Link and sends the user's Commands."""

    def __init__(self, client: MqttClient, clock: Clock) -> None:
        """Create the app.

        Args:
            client: An unconnected MQTT client with the app's own persistent session; it raises
                `aiomqtt.MqttError` when the connection fails or is lost, and can connect again.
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
        """Stay connected, follow the State and keep the Screen current until cancelled."""
        async with asyncio.TaskGroup() as group:
            group.create_task(self._stay_connected())
            group.create_task(self._tick())

    def turn(self, step: int) -> None:
        """Move between the idle Pages, `step` Pages forward or back."""
        self._display.turn(step)
        self._show()

    async def send(self, command: CommandName, task_id: str | None = None) -> None:
        """Publish a Command for the Bridge.

        Pause, Resume and `start_pomodoro` are dropped unless the Link is live. Any Command is
        dropped, with a warning, while the broker connection is down; it would be stale by the
        time it arrived.

        Args:
            command: The Command.
            task_id: The Task to start, for `start_pomodoro` only.
        """
        now = self._clock.now()
        if command in NEEDS_LIVE and self._display.link(now) is not Link.LIVE:
            log.info("not sending %s: the Link is not live", command)
            return
        try:
            await self._client.publish(
                COMMAND_TOPIC.name,
                Command(command, now, task_id).to_json(),
                COMMAND_TOPIC.qos,
                retain=COMMAND_TOPIC.retain,
            )
        except MqttError as error:
            log.warning("%s not sent: %s", command, error)

    async def _stay_connected(self) -> None:
        while True:
            try:
                await self._client.connect()
            except MqttError as error:
                log.warning("cannot reach the broker: %s", error)
            else:
                await self._follow()
            await self._clock.sleep(RECONNECT_S)

    async def _follow(self) -> None:
        """Follow the broker until the connection is lost (or the app stops)."""
        self._display.connected(self._clock.now())
        self._show()
        try:
            for topic in SUBSCRIPTIONS:
                await self._client.subscribe(topic.name, topic.qos)
            async for message in self._client.messages():
                self._take(message)
        except MqttError as error:
            log.warning("lost the broker: %s", error)
        finally:
            self._display.lost(self._clock.now())
            self._show()
            with contextlib.suppress(MqttError):
                await self._client.disconnect()

    def _take(self, message: Incoming) -> None:
        now = self._clock.now()
        if message.topic == HEARTBEAT_TOPIC.name:
            self._display.heard(now, now)
        elif message.topic == BRIDGE_TOPIC.name:
            # No status (an empty retained payload) does not block the Link, as on the board.
            self._display.bridge_status(online=message.payload != BRIDGE_OFFLINE.encode(), now=now)
        else:
            try:
                state = parse_state(message.payload)
            except ContractError as error:
                log.warning("ignoring a State that breaks the contract: %s", error)
                return
            self._display.apply(state, now)
        self._show()

    async def _tick(self) -> None:
        while True:
            await self._clock.sleep(TICK_S)
            self._show()

    def _show(self) -> None:
        screen = self.screen()
        for watcher in self._watchers:
            watcher(screen)
