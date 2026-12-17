"""Helpers for driving the desktop app: MQTT in, screen out."""

import asyncio
import os
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import TYPE_CHECKING

import httpx2
from aiomqtt import MqttError
from harness import Message
from nicegui import core, ui
from nicegui.testing.general import nicegui_reset_globals, prepare_simulation
from nicegui.testing.user import User

from heads_down.contract import (
    BRIDGE_TOPIC,
    COMMAND_TOPIC,
    FINISHED_TOPIC,
    HEARTBEAT_TOPIC,
    STATE_TOPIC,
    Command,
    Finished,
    Mode,
    State,
    TaskRef,
    Timer,
    TimerKind,
    TimerStatus,
    parse_command,
    parse_finished,
)
from heads_down_desk.ui import install

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from harness import FakeClock, FakeMqttClient, InMemoryBroker

    from heads_down_desk.app import DeskApp

DESK_ID = "desk-under-test"
"""The app's MQTT client id in tests."""

_LOST = Message("<connection lost>", b"")


class FlakyConnection:
    """The app's MQTT client, whose connection a test can lose and whose broker can refuse it.

    It behaves like the real client: once the connection is lost, reading messages and
    publishing raise `MqttError`, and connecting again resumes the persistent session.

    Attributes:
        refusing: While true, `connect` fails as it does with the broker unreachable (asleep).
    """

    def __init__(self, client: FakeMqttClient) -> None:
        self._client = client
        self.refusing = False

    async def connect(self) -> None:
        """Connect, unless the broker is refusing."""
        if self.refusing:
            msg = "broker unreachable"
            raise MqttError(msg)
        await self._client.connect()

    async def disconnect(self) -> None:
        """Disconnect cleanly."""
        await self._client.disconnect()

    async def subscribe(self, topic_filter: str, qos: int = 0) -> None:
        """Subscribe, receiving matching retained messages."""
        await self._client.subscribe(topic_filter, qos)

    async def publish(
        self, topic: str, payload: str, qos: int = 0, *, retain: bool = False
    ) -> None:
        """Publish, failing while the connection is down."""
        if not self._client.connected:
            msg = "not connected"
            raise MqttError(msg)
        await self._client.publish(topic, payload, qos, retain=retain)

    async def messages(self) -> AsyncIterator[Message]:
        """Yield delivered messages until the connection is lost."""
        while True:
            message = await self._client.inbox.get()
            if message is _LOST:
                msg = "Disconnected during message iteration"
                raise MqttError(msg)
            yield message

    async def vanish(self) -> None:
        """Lose the connection without the client noticing yet, as before a keepalive runs out."""
        await self._client.drop()

    async def lose(self) -> None:
        """Lose the connection, as a network change or sleep does."""
        await self._client.drop()
        self._client.inbox.put_nowait(_LOST)


@asynccontextmanager
async def simulate(setup: Callable[[], Callable[[], None]]) -> AsyncGenerator[User]:
    """Run the app like `ui.run` would, with `setup` registering it before NiceGUI starts.

    NiceGUI's own `user_simulation` resets the app before calling `ui.run`, which drops startup
    handlers registered earlier, so this mirrors it with a hook in between.
    """
    with nicegui_reset_globals():
        os.environ["NICEGUI_USER_SIMULATION"] = "true"
        try:
            prepare_simulation()
            ui.run(setup(), storage_secret="simulated secret")  # noqa: S106 - a test value
            async with (
                core.app.router.lifespan_context(core.app),
                httpx2.AsyncClient(
                    transport=httpx2.ASGITransport(core.app), base_url="http://test"
                ) as client,
            ):
                yield User(client)
        finally:
            os.environ.pop("NICEGUI_USER_SIMULATION", None)


@asynccontextmanager
async def open_app(desk: DeskApp) -> AsyncGenerator[User]:
    """Start `desk` in NiceGUI with the simulated user on its page; leaving quits the app."""
    async with simulate(lambda: install(desk)) as user:
        await user.open("/")
        await settle()
        yield user


async def settle() -> None:
    """Let the app's tasks handle what has been delivered."""
    for _ in range(5):
        await asyncio.sleep(0)


async def publish_state(bridge: FakeMqttClient, state: State) -> None:
    """Publish a State the way the Bridge does, then let the app take it in."""
    await bridge.publish(STATE_TOPIC.name, state.to_json(), STATE_TOPIC.qos, retain=True)
    await settle()


async def heartbeat(bridge: FakeMqttClient) -> None:
    """Publish a heartbeat the way the Bridge does, then let the app take it in."""
    await bridge.publish(HEARTBEAT_TOPIC.name, "beat", HEARTBEAT_TOPIC.qos)
    await settle()


async def advance_live(bridge: FakeMqttClient, clock: FakeClock, seconds: int) -> None:
    """Move time on while the Bridge heartbeats every 10 s, so the Link stays live."""
    while seconds > 0:
        step = min(10, seconds)
        await clock.advance(step)
        await heartbeat(bridge)
        seconds -= step


async def bridge_status(bridge: FakeMqttClient, status: str) -> None:
    """Publish the retained Bridge status (`online` or `offline`), then let the app take it in."""
    await bridge.publish(BRIDGE_TOPIC.name, status, BRIDGE_TOPIC.qos, retain=BRIDGE_TOPIC.retain)
    await settle()


def focus(
    clock: FakeClock,
    *,
    left_s: int = 1500,
    paused: bool = False,
    title: str = "Write the report",
) -> State:
    """A focus State for a Pomodoro with `left_s` to go."""
    timer = (
        Timer(TimerKind.POMODORO, TimerStatus.PAUSED, 1500, remaining_s=left_s)
        if paused
        else Timer(
            TimerKind.POMODORO,
            TimerStatus.RUNNING,
            1500,
            ends_at=clock.now() + timedelta(seconds=left_s),
        )
    )
    return State(Mode.FOCUS, clock.now(), timer=timer, task=TaskRef("tasks/report.md", title))


def commands(broker: InMemoryBroker) -> list[Command]:
    """Every Command published so far, oldest first."""
    return [parse_command(m.payload) for m in broker.published if m.topic == COMMAND_TOPIC.name]


def finished(broker: InMemoryBroker) -> list[Finished]:
    """Every Finished message published so far, oldest first."""
    return [
        parse_finished(m.payload)
        for m in broker.published
        if m.topic == FINISHED_TOPIC.name and m.qos == FINISHED_TOPIC.qos and not m.retain
    ]


def rest(
    clock: FakeClock,
    *,
    left_s: int = 300,
    next_task: TaskRef | None = None,
    skip_allowed: bool = False,
) -> State:
    """A break State with `left_s` to go."""
    timer = Timer(
        TimerKind.BREAK, TimerStatus.RUNNING, 300, ends_at=clock.now() + timedelta(seconds=left_s)
    )
    return State(
        Mode.BREAK, clock.now(), timer=timer, task=next_task, skip_break_allowed=skip_allowed
    )


def press(user: User, key: str, action: str = "keydown", *, shift: bool = False) -> None:
    """Press (or release) a key anywhere in the window, with Shift held if `shift`."""
    user.find(ui.keyboard).trigger(
        "key",
        {
            "action": action,
            "key": key,
            "code": key,
            "location": 0,
            "repeat": False,
            "altKey": False,
            "ctrlKey": False,
            "metaKey": False,
            "shiftKey": shift,
        },
    )
