"""Stopping a Pomodoro early: TaskNotes stops it, the time worked is logged, the desk goes idle."""

import asyncio
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest
from harness import FakeClock, FakeMqttClient, FakeTaskNotes, InMemoryBroker, Message, TempVault
from harness.tasknotes import WebhookSender

from heads_down.bridge import Bridge, Will
from heads_down.contract import (
    COMMAND_TOPIC,
    STATE_TOPIC,
    Command,
    CommandName,
    Mode,
    State,
    parse_state,
)

if TYPE_CHECKING:
    from pathlib import Path

    from heads_down.config import Config

TASK = "Tasks/Write report.md"
STATUS = ("GET", "/api/pomodoro/status")
STOP = ("POST", "/api/pomodoro/stop")
NOTE = """---
title: Write report
status: open
---
Body.
"""
STOPPED = "description: 'heads-down: Pomodoro stopped early'"


@pytest.fixture
def bridge(
    broker: InMemoryBroker, clock: FakeClock, config: Config, tasknotes: FakeTaskNotes
) -> Bridge:
    def factory(will: Will) -> FakeMqttClient:
        message = Message(will.topic, will.payload.encode(), will.qos, retain=will.retain)
        return broker.client(config.mqtt.client_id, persistent=True, will=message)

    return Bridge(config, factory, clock, tasknotes=tasknotes)


@pytest.fixture
async def display(broker: InMemoryBroker) -> FakeMqttClient:
    client = broker.client("display", persistent=True)
    await client.connect()
    await client.subscribe(STATE_TOPIC.name, qos=1)
    return client


@pytest.fixture
def note(vault: TempVault) -> Path:
    return vault.write_task(TASK, NOTE)


@pytest.fixture(autouse=True)
def quiet_tasknotes(tasknotes: FakeTaskNotes) -> None:
    tasknotes.stub_ok(
        "POST", "/api/tasks/query", {"tasks": [{"id": TASK, "title": "Write report"}]}
    )
    tasknotes.stub_ok("GET", "/api/webhooks", [])
    tasknotes.stub_ok("POST", "/api/webhooks")


def status(remaining_s: int, *, running: bool = True) -> dict[str, Any]:
    session = {"taskPath": TASK, "plannedDuration": 25, "type": "work"}
    return {
        "success": True,
        "data": {"isRunning": running, "timeRemaining": remaining_s, "currentSession": session},
    }


NO_POMODORO: dict[str, Any] = {
    "success": True,
    "data": {"isRunning": False, "timeRemaining": 1500, "currentSession": None},
}


async def settle() -> None:
    for _ in range(20):
        await asyncio.sleep(0)


def stops_cleanly(tasknotes: FakeTaskNotes) -> None:
    """TaskNotes accepts the stop and then reports no Pomodoro."""
    tasknotes.stub_ok(*STOP)
    tasknotes.on_call(*STOP, lambda: tasknotes.stub(*STATUS, NO_POMODORO))


async def run_with(
    bridge: Bridge, tasknotes: FakeTaskNotes, display: FakeMqttClient, reported: dict[str, Any]
) -> asyncio.Task[None]:
    tasknotes.stub(*STATUS, reported)
    task = asyncio.create_task(bridge.run())
    await settle()
    display.received()
    return task


async def send(display: FakeMqttClient, clock: FakeClock, name: CommandName) -> None:
    command = Command(name, clock.now())
    await display.publish(COMMAND_TOPIC.name, command.to_json(), COMMAND_TOPIC.qos)
    await settle()


def states(display: FakeMqttClient) -> list[State]:
    return [parse_state(m.payload) for m in display.received() if m.topic == STATE_TOPIC.name]


def last_state(display: FakeMqttClient) -> State:
    return states(display)[-1]


async def test_stopping_a_running_pomodoro_logs_the_time_worked_and_goes_idle(
    bridge: Bridge,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    display: FakeMqttClient,
    note: Path,
) -> None:
    task = await run_with(bridge, tasknotes, display, status(1200))  # 5 minutes in
    stops_cleanly(tasknotes)

    await send(display, clock, CommandName.STOP_POMODORO)

    assert len(tasknotes.calls_to(*STOP)) == 1
    text = note.read_text(encoding="utf-8")
    assert "startTime: '2026-01-05T08:55:00.000Z'" in text
    assert "endTime: '2026-01-05T09:00:00.000Z'" in text
    assert text.count(STOPPED) == 1
    assert text.endswith("---\nBody.\n")
    state = last_state(display)
    assert state.mode is Mode.IDLE
    assert state.timer is None
    assert [t.id for t in state.tasks] == [TASK]
    task.cancel()


async def test_time_spent_paused_is_not_logged(
    bridge: Bridge,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    display: FakeMqttClient,
    note: Path,
) -> None:
    # Paused after 10 minutes of work, then left paused for half an hour.
    task = await run_with(bridge, tasknotes, display, status(900, running=False))
    await clock.advance(1800)
    display.received()
    stops_cleanly(tasknotes)

    await send(display, clock, CommandName.STOP_POMODORO)

    text = note.read_text(encoding="utf-8")
    assert "startTime: '2026-01-05T09:20:00.000Z'" in text
    assert "endTime: '2026-01-05T09:30:00.000Z'" in text
    assert text.count(STOPPED) == 1
    assert last_state(display).mode is Mode.IDLE
    task.cancel()


async def test_less_than_a_minute_worked_is_not_logged(
    bridge: Bridge,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    display: FakeMqttClient,
    note: Path,
) -> None:
    task = await run_with(bridge, tasknotes, display, status(1441))  # 59 seconds in
    stops_cleanly(tasknotes)

    await send(display, clock, CommandName.STOP_POMODORO)

    assert len(tasknotes.calls_to(*STOP)) == 1
    assert note.read_text(encoding="utf-8") == NOTE
    assert last_state(display).mode is Mode.IDLE
    task.cancel()


async def test_exactly_a_minute_worked_is_logged(
    bridge: Bridge,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    display: FakeMqttClient,
    note: Path,
) -> None:
    task = await run_with(bridge, tasknotes, display, status(1440))
    stops_cleanly(tasknotes)

    await send(display, clock, CommandName.STOP_POMODORO)

    assert "startTime: '2026-01-05T08:59:00.000Z'" in note.read_text(encoding="utf-8")
    task.cancel()


async def test_no_break_follows_a_stopped_pomodoro(
    bridge: Bridge,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    display: FakeMqttClient,
    note: Path,
) -> None:
    task = await run_with(bridge, tasknotes, display, status(1200))
    stops_cleanly(tasknotes)
    await send(display, clock, CommandName.STOP_POMODORO)
    (call,) = tasknotes.calls_to("POST", "/api/webhooks")
    assert call.body is not None
    sender = WebhookSender(call.body["secret"])

    assert await sender.deliver(bridge.handle_webhook, "pomodoro.interrupted", {}) == 200
    await clock.advance(10)

    assert {s.mode for s in states(display)} == {Mode.IDLE}
    task.cancel()


async def test_stop_is_ignored_when_idle_and_the_state_republished(
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task = await run_with(bridge, tasknotes, display, NO_POMODORO)
    stops_cleanly(tasknotes)

    await send(display, clock, CommandName.STOP_POMODORO)

    assert tasknotes.calls_to(*STOP) == []
    assert last_state(display).mode is Mode.IDLE
    task.cancel()


async def test_stop_is_ignored_while_a_meeting_breaks_in(
    bridge: Bridge,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    display: FakeMqttClient,
    vault: TempVault,
) -> None:
    note = vault.write_task(TASK, NOTE)
    start = (clock.now() + timedelta(minutes=3)).astimezone().strftime("%Y-%m-%dT%H:%M")
    vault.write_meeting("Standup", "Standup", start)
    task = await run_with(bridge, tasknotes, display, status(1200))
    stops_cleanly(tasknotes)

    await send(display, clock, CommandName.STOP_POMODORO)

    assert tasknotes.calls_to(*STOP) == []
    assert note.read_text(encoding="utf-8") == NOTE
    assert last_state(display).mode is Mode.MEETING_SOON
    task.cancel()


async def test_nothing_is_logged_when_tasknotes_will_not_stop(
    bridge: Bridge,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    display: FakeMqttClient,
    note: Path,
) -> None:
    task = await run_with(bridge, tasknotes, display, status(1200))  # stop is not stubbed: fails

    await send(display, clock, CommandName.STOP_POMODORO)

    assert len(tasknotes.calls_to(*STOP)) == 1
    assert note.read_text(encoding="utf-8") == NOTE
    assert last_state(display).mode is Mode.FOCUS
    task.cancel()


async def test_a_pomodoro_already_ended_elsewhere_is_not_stopped_again(
    bridge: Bridge,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    display: FakeMqttClient,
    note: Path,
) -> None:
    task = await run_with(bridge, tasknotes, display, status(1200))
    stops_cleanly(tasknotes)
    tasknotes.stub(*STATUS, NO_POMODORO)  # stopped in Obsidian since the last poll

    await send(display, clock, CommandName.STOP_POMODORO)

    assert tasknotes.calls_to(*STOP) == []
    assert note.read_text(encoding="utf-8") == NOTE
    assert last_state(display).mode is Mode.IDLE
    task.cancel()
