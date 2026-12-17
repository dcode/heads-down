"""The desktop display: a second display on the Bridge contract, independent of any window.

`DeskApp` owns the MQTT session and the clock. It feeds each State, heartbeat and Bridge status
into the `Display` rules, re-derives the `Screen` once a second so countdowns run and the Link is
judged locally, and tells whoever watches it. It keeps the broker connection up by itself: when
the connection is lost (a network change, or the computer sleeping) it reconnects every
`RECONNECT_S`. Commands go out with the contract's QoS and retain rules. The MQTT client and the
clock are injected, so tests drive it through the Bridge harness.

When a countdown runs out while the Link is not live, it publishes a Finished message as soon as
the broker connection is up, at QoS 1 so the broker holds it for the Bridge. Until then the
message waits, and the countdown in progress and every unsent message are saved to disk
(`SavedCountdown`), so quitting and reopening the app loses neither.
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
    FINISHED_TOPIC,
    HEARTBEAT_TOPIC,
    STATE_TOPIC,
    Command,
    CommandName,
    ContractError,
    Finished,
    parse_state,
)
from heads_down_desk.display import NEEDS_LIVE, Display, Link, Screen
from heads_down_desk.saved import Saved, SavedCountdown

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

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

    def __init__(self, client: MqttClient, clock: Clock, *, saved: Path) -> None:
        """Create the app, carrying on any countdown and unsent messages from the last run.

        Args:
            client: An unconnected MQTT client with the app's own persistent session; it raises
                `aiomqtt.MqttError` when the connection fails or is lost, and can connect again.
            clock: The time source.
            saved: The JSON file that keeps the countdown in progress and the unsent Finished
                messages between runs; it need not exist yet.
        """
        self._client = client
        self._clock = clock
        self._display = Display()
        self._watchers: list[Callable[[Screen], None]] = []
        self._saved = SavedCountdown(saved)
        restored = self._saved.load()
        if restored.countdown is not None:
            self._display.restore(restored.countdown)
        self._unsent: list[Finished] = list(restored.unsent)
        self._online = False
        self._reporting = asyncio.Lock()  # the tick and a reconnect may both report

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
        self._refresh()

    def look_away(self) -> None:
        """Show the idle Pages over the focus or Break countdown, which keeps running."""
        self._display.look_away()
        self._refresh()

    def look_back(self) -> None:
        """Return from looking away to the countdown."""
        self._display.look_back()
        self._refresh()

    def close_overlay(self) -> None:
        """Close the confirmation to stop, or return from looking away."""
        self._display.close_overlay()
        self._refresh()

    def ask_stop(self) -> None:
        """Ask to stop the Pomodoro: shows the confirmation, from the focus Page while live."""
        self._display.ask_stop(self._clock.now())
        self._refresh()

    def keep_going(self) -> None:
        """Close the confirmation to stop; the Pomodoro carries on."""
        self._display.keep_going()
        self._refresh()

    async def stop(self) -> None:
        """Close the confirmation and send `stop_pomodoro` (only while the Link is live)."""
        self.keep_going()
        await self.send(CommandName.STOP_POMODORO)

    async def send(self, command: CommandName, task_id: str | None = None) -> None:
        """Publish a Command for the Bridge.

        Pause, Resume, `start_pomodoro` and `stop_pomodoro` are dropped unless the Link is live.
        Any Command is dropped, with a warning, while the broker connection is down; it would be
        stale by the time it arrived.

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
        self._refresh()
        try:
            for topic in SUBSCRIPTIONS:
                await self._client.subscribe(topic.name, topic.qos)
            self._online = True
            await self._report()
            async for message in self._client.messages():
                self._take(message)
        except MqttError as error:
            log.warning("lost the broker: %s", error)
        finally:
            self._online = False
            self._display.lost(self._clock.now())
            self._refresh()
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
        self._refresh()

    async def _tick(self) -> None:
        while True:
            await self._clock.sleep(TICK_S)
            self._refresh()
            await self._report()

    async def _report(self) -> None:
        """Publish the unsent Finished messages, oldest first, while the broker is up."""
        async with self._reporting:
            while self._online and self._unsent:
                message = self._unsent[0]
                try:
                    await self._client.publish(
                        FINISHED_TOPIC.name,
                        message.to_json(),
                        FINISHED_TOPIC.qos,
                        retain=FINISHED_TOPIC.retain,
                    )
                except MqttError as error:
                    log.warning("Finished not sent yet: %s", error)
                    return
                self._unsent.remove(message)
                self._save()

    def _save(self) -> None:
        self._saved.save(Saved(self._display.countdown, tuple(self._unsent)))

    def _refresh(self) -> None:
        """Queue any Finished message now due, save what must survive a restart, and show."""
        now = self._clock.now()
        if (message := self._display.take_finished(now)) is not None:
            self._unsent.append(message)
        self._save()
        self._show(self._display.screen(now))

    def _show(self, screen: Screen) -> None:
        for watcher in self._watchers:
            watcher(screen)
