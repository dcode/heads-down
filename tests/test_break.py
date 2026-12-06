"""Break: a completed Pomodoro leads to a countdown, which can be skipped only when allowed."""

import asyncio
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from harness import FakeClock, FakeMqttClient, FakeTaskNotes, InMemoryBroker, Message, WebhookSender

from heads_down.bridge import Bridge, Will
from heads_down.config import Config, MqttConfig, TaskNotesConfig, VaultConfig
from heads_down.contract import (
    COMMAND_TOPIC,
    STATE_TOPIC,
    Command,
    CommandName,
    Mode,
    State,
    TimerKind,
    TimerStatus,
    parse_state,
)

TASK = "Tasks/Write report.md"
NEXT = "Tasks/Call back.md"
QUERY = ("POST", "/api/tasks/query")
BREAK_S = 300


def make_config(tmp_path: Path, *, allow_skip_break: bool) -> Config:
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
        vault=VaultConfig(path=tmp_path),
        heartbeat_s=10,
        allow_skip_break=allow_skip_break,
    )


def make_bridge(
    broker: InMemoryBroker, clock: FakeClock, config: Config, tasknotes: FakeTaskNotes
) -> Bridge:
    def factory(will: Will) -> FakeMqttClient:
        message = Message(will.topic, will.payload.encode(), will.qos, retain=will.retain)
        return broker.client(config.mqtt.client_id, persistent=True, will=message)

    return Bridge(config, factory, clock, tasknotes=tasknotes)


@pytest.fixture
def bridge(
    broker: InMemoryBroker, clock: FakeClock, tmp_path: Path, tasknotes: FakeTaskNotes
) -> Bridge:
    return make_bridge(broker, clock, make_config(tmp_path, allow_skip_break=False), tasknotes)


@pytest.fixture
def skippable(
    broker: InMemoryBroker, clock: FakeClock, tmp_path: Path, tasknotes: FakeTaskNotes
) -> Bridge:
    return make_bridge(broker, clock, make_config(tmp_path, allow_skip_break=True), tasknotes)


@pytest.fixture
async def display(broker: InMemoryBroker) -> FakeMqttClient:
    client = broker.client("display", persistent=True)
    await client.connect()
    await client.subscribe(STATE_TOPIC.name, qos=1)
    return client


async def settle() -> None:
    for _ in range(10):
        await asyncio.sleep(0)


def pomodoro(remaining_s: int, kind: str = "work", task: str | None = TASK) -> dict[str, Any]:
    session: dict[str, Any] = {"plannedDuration": 25 if kind == "work" else 5, "type": kind}
    if task is not None:
        session["taskPath"] = task
    return {
        "success": True,
        "data": {"isRunning": True, "timeRemaining": remaining_s, "currentSession": session},
    }


NO_POMODORO: dict[str, Any] = {
    "success": True,
    "data": {"isRunning": False, "timeRemaining": 1500, "currentSession": None},
}


def today(*ids: str) -> dict[str, Any]:
    tasks = [{"id": i, "title": i.removeprefix("Tasks/").removesuffix(".md")} for i in ids]
    return {"success": True, "data": {"tasks": tasks, "total": len(tasks)}}


def states(display: FakeMqttClient) -> list[State]:
    return [parse_state(m.payload) for m in display.received() if m.topic == STATE_TOPIC.name]


def last_state(display: FakeMqttClient) -> State:
    return states(display)[-1]


async def focusing(
    bridge: Bridge, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> tuple[asyncio.Task[None], WebhookSender]:
    """Run the Bridge with a Pomodoro in progress and today's Tasks stubbed."""
    tasknotes.stub("GET", "/api/pomodoro/status", pomodoro(1500))
    tasknotes.stub(*QUERY, today(TASK, NEXT))
    tasknotes.stub_ok("GET", "/api/webhooks", [])
    tasknotes.stub_ok("POST", "/api/webhooks")
    task = asyncio.create_task(bridge.run())
    await settle()
    (call,) = tasknotes.calls_to("POST", "/api/webhooks")
    assert call.body is not None
    display.received()
    return task, WebhookSender(call.body["secret"])


async def complete(sender: WebhookSender, bridge: Bridge, tasknotes: FakeTaskNotes) -> None:
    tasknotes.stub("GET", "/api/pomodoro/status", NO_POMODORO)
    assert await sender.deliver(bridge.handle_webhook, "pomodoro.completed", {}) == 200
    await settle()


async def send(
    display: FakeMqttClient, clock: FakeClock, name: CommandName, task_id: str | None = None
) -> None:
    command = Command(name, clock.now(), task_id)
    await display.publish(COMMAND_TOPIC.name, command.to_json(), COMMAND_TOPIC.qos)
    await settle()


async def test_a_completed_pomodoro_leads_to_a_break_with_ends_at_and_the_next_task(
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task, sender = await focusing(bridge, tasknotes, display)

    await complete(sender, bridge, tasknotes)

    state = last_state(display)
    assert state.mode is Mode.BREAK
    assert state.timer is not None
    assert (state.timer.kind, state.timer.status) == (TimerKind.BREAK, TimerStatus.RUNNING)
    assert state.timer.duration_s == BREAK_S
    assert state.timer.ends_at == clock.now() + timedelta(seconds=BREAK_S)
    assert state.task is not None
    assert state.task.id == NEXT
    assert state.tasks == ()
    assert state.skip_break_allowed is False
    task.cancel()


async def test_a_break_without_another_task_has_no_next_task(
    bridge: Bridge, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task, sender = await focusing(bridge, tasknotes, display)
    tasknotes.stub(*QUERY, today(TASK))

    await complete(sender, bridge, tasknotes)

    state = last_state(display)
    assert state.mode is Mode.BREAK
    assert state.task is None
    task.cancel()


async def test_a_break_session_reported_by_taskNotes_sets_the_countdown(  # noqa: N802
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task, sender = await focusing(bridge, tasknotes, display)
    tasknotes.stub("GET", "/api/pomodoro/status", pomodoro(240, "short-break", task=None))

    assert await sender.deliver(bridge.handle_webhook, "pomodoro.completed", {}) == 200
    await settle()

    state = last_state(display)
    assert state.mode is Mode.BREAK
    assert state.timer is not None
    assert state.timer.duration_s == BREAK_S
    assert state.timer.ends_at == clock.now() + timedelta(seconds=240)
    assert state.task is not None
    assert state.task.id == NEXT
    task.cancel()


async def test_polling_keeps_the_break_going_and_does_not_republish_it(
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task, sender = await focusing(bridge, tasknotes, display)
    await complete(sender, bridge, tasknotes)
    display.received()

    await clock.advance(5)
    await clock.advance(5)

    assert [s.mode for s in states(display)] == [Mode.BREAK]  # the heartbeat only
    task.cancel()


async def test_the_break_ending_returns_the_bridge_to_idle(
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task, sender = await focusing(bridge, tasknotes, display)
    await complete(sender, bridge, tasknotes)
    display.received()

    await clock.advance(BREAK_S - 10)
    assert {s.mode for s in states(display)} == {Mode.BREAK}
    await clock.advance(10)

    state = last_state(display)
    assert state.mode is Mode.IDLE
    assert state.timer is None
    assert [t.id for t in state.tasks] == [TASK, NEXT]
    task.cancel()


async def test_skip_break_is_honored_when_the_option_is_on(
    skippable: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task, sender = await focusing(skippable, tasknotes, display)
    await complete(sender, skippable, tasknotes)
    assert last_state(display).skip_break_allowed is True
    tasknotes.stub_ok("POST", "/api/pomodoro/stop")

    await send(display, clock, CommandName.SKIP_BREAK)

    assert last_state(display).mode is Mode.IDLE
    assert len(tasknotes.calls_to("POST", "/api/pomodoro/stop")) == 1
    task.cancel()


async def test_skip_break_still_ends_the_break_when_taskNotes_cannot_stop_it(  # noqa: N802
    skippable: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task, sender = await focusing(skippable, tasknotes, display)
    await complete(sender, skippable, tasknotes)

    await send(display, clock, CommandName.SKIP_BREAK)

    assert last_state(display).mode is Mode.IDLE
    task.cancel()


async def test_skip_break_is_ignored_when_the_option_is_off(
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task, sender = await focusing(bridge, tasknotes, display)
    await complete(sender, bridge, tasknotes)
    tasknotes.stub_ok("POST", "/api/pomodoro/stop")

    await send(display, clock, CommandName.SKIP_BREAK)

    assert last_state(display).mode is Mode.BREAK
    assert tasknotes.calls_to("POST", "/api/pomodoro/stop") == []
    task.cancel()


async def test_skip_break_outside_a_break_is_ignored(
    skippable: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task, _ = await focusing(skippable, tasknotes, display)
    tasknotes.stub_ok("POST", "/api/pomodoro/stop")

    await send(display, clock, CommandName.SKIP_BREAK)

    assert last_state(display).mode is Mode.FOCUS
    assert tasknotes.calls_to("POST", "/api/pomodoro/stop") == []
    task.cancel()


async def test_a_pomodoro_started_during_a_break_replaces_it(
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task, sender = await focusing(bridge, tasknotes, display)
    await complete(sender, bridge, tasknotes)
    tasknotes.stub("GET", "/api/pomodoro/status", pomodoro(1500, task=NEXT))
    tasknotes.stub_ok("POST", "/api/pomodoro/start")

    await send(display, clock, CommandName.START_POMODORO, NEXT)

    state = last_state(display)
    assert state.mode is Mode.FOCUS
    assert state.task is not None
    assert state.task.id == NEXT
    task.cancel()


async def test_polling_a_taskNotes_break_does_not_make_the_countdown_jump(  # noqa: N802
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task, sender = await focusing(bridge, tasknotes, display)
    tasknotes.stub("GET", "/api/pomodoro/status", pomodoro(240, "short-break", task=None))
    await sender.deliver(bridge.handle_webhook, "pomodoro.completed", {})
    await settle()
    display.received()
    tasknotes.stub("GET", "/api/pomodoro/status", pomodoro(235, "short-break", task=None))

    await clock.advance(5)

    assert display.received() == []
    task.cancel()


async def test_a_late_completed_webhook_does_not_cut_in_on_a_pomodoro_already_running(
    bridge: Bridge, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task, sender = await focusing(bridge, tasknotes, display)

    assert await sender.deliver(bridge.handle_webhook, "pomodoro.completed", {}) == 200

    assert display.received() == []
    task.cancel()
