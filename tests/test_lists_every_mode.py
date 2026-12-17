"""Today's agenda and Tasks ride along in every State, so the display can look away from a timer."""

import asyncio
from typing import TYPE_CHECKING, Any

import pytest
from harness import FakeClock, FakeMqttClient, FakeTaskNotes, InMemoryBroker, Message, TempVault

from heads_down.bridge import Bridge, Will
from heads_down.contract import STATE_TOPIC, AgendaItem, AgendaKind, Mode, State, parse_state

if TYPE_CHECKING:
    from heads_down.config import Config

TASK = "Tasks/Write report.md"
NEXT = "Tasks/Call back.md"
BLOCK = AgendaItem(AgendaKind.TIME_BLOCK, "Deep work", "13:00", "15:00")
BREAK_SESSION: dict[str, Any] = {
    "success": True,
    "data": {
        "isRunning": True,
        "timeRemaining": 240,
        "currentSession": {"plannedDuration": 5, "type": "short-break"},
    },
}


def pomodoro(remaining_s: int, *, paused: bool = False) -> dict[str, Any]:
    session = {"taskPath": TASK, "plannedDuration": 25, "type": "work"}
    return {
        "success": True,
        "data": {"isRunning": not paused, "timeRemaining": remaining_s, "currentSession": session},
    }


def today(*ids: str) -> dict[str, Any]:
    tasks = [{"id": i, "title": i.removeprefix("Tasks/").removesuffix(".md")} for i in ids]
    return {"success": True, "data": {"tasks": tasks, "total": len(tasks)}}


async def settle() -> None:
    for _ in range(10):
        await asyncio.sleep(0)


def last_state(display: FakeMqttClient) -> State:
    states = [m for m in display.received() if m.topic == STATE_TOPIC.name]
    return parse_state(states[-1].payload)


@pytest.fixture
async def display(broker: InMemoryBroker) -> FakeMqttClient:
    client = broker.client("display", persistent=True)
    await client.connect()
    await client.subscribe(STATE_TOPIC.name, qos=1)
    return client


@pytest.fixture
def run_bridge(
    broker: InMemoryBroker,
    clock: FakeClock,
    config: Config,
    tasknotes: FakeTaskNotes,
    vault: TempVault,
) -> Any:
    """Start a Bridge over a vault whose daily note has one Time block, with two Tasks today."""
    date = clock.now().astimezone().date().isoformat()
    block = {"id": "b1", "title": "Deep work", "startTime": "13:00", "endTime": "15:00"}
    vault.write_daily(date, [block])
    (vault.root / "Daily" / f"{date}.md").rename(vault.root / f"{date}.md")
    tasknotes.stub("POST", "/api/tasks/query", today(TASK, NEXT))
    tasknotes.stub_ok("GET", "/api/webhooks", [])
    tasknotes.stub_ok("POST", "/api/webhooks")

    async def go(status: dict[str, Any]) -> asyncio.Task[None]:
        def factory(will: Will) -> FakeMqttClient:
            message = Message(will.topic, will.payload.encode(), will.qos, retain=will.retain)
            return broker.client(config.mqtt.client_id, persistent=True, will=message)

        tasknotes.stub("GET", "/api/pomodoro/status", status)
        task = asyncio.create_task(Bridge(config, factory, clock, tasknotes=tasknotes).run())
        await settle()
        return task

    return go


@pytest.mark.parametrize("paused", [False, True])
async def test_a_focus_state_carries_todays_agenda_and_tasks(
    run_bridge: Any, display: FakeMqttClient, *, paused: bool
) -> None:
    task = await run_bridge(pomodoro(1500, paused=paused))

    state = last_state(display)
    assert state.mode is Mode.FOCUS
    assert state.agenda == (BLOCK,)
    assert [t.id for t in state.tasks] == [TASK, NEXT]
    task.cancel()


async def test_a_break_state_carries_todays_agenda_and_tasks_and_still_offers_the_next_task(
    run_bridge: Any, display: FakeMqttClient, tasknotes: FakeTaskNotes, clock: FakeClock
) -> None:
    task = await run_bridge(pomodoro(60))
    tasknotes.stub("GET", "/api/pomodoro/status", BREAK_SESSION)

    await clock.advance(10)  # the heartbeat finds TaskNotes on a Break
    await settle()

    state = last_state(display)
    assert state.mode is Mode.BREAK
    assert state.agenda == (BLOCK,)
    assert [t.id for t in state.tasks] == [TASK, NEXT]
    assert state.task is not None
    assert state.task.id == NEXT
    task.cancel()


async def test_tasks_are_requeried_while_a_pomodoro_runs(
    run_bridge: Any, display: FakeMqttClient, tasknotes: FakeTaskNotes, clock: FakeClock
) -> None:
    task = await run_bridge(pomodoro(1500))
    tasknotes.stub("POST", "/api/tasks/query", today(NEXT))

    await clock.advance(10)
    await settle()

    assert [t.id for t in last_state(display).tasks] == [NEXT]
    task.cancel()
