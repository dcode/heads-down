"""The idle State lists today's Tasks, queried from TaskNotes through the harness fake."""

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Any

import pytest
from harness import FakeClock, FakeMqttClient, FakeTaskNotes, InMemoryBroker, Message

from heads_down.bridge import Bridge, Will
from heads_down.contract import (
    STATE_TOPIC,
    AgendaItem,
    AgendaKind,
    State,
    TaskRef,
    parse_state,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from heads_down.config import Config

QUERY = ("POST", "/api/tasks/query")


def make_bridge(
    broker: InMemoryBroker, clock: FakeClock, config: Config, tasknotes: FakeTaskNotes | None
) -> Bridge:
    def factory(will: Will) -> FakeMqttClient:
        message = Message(will.topic, will.payload.encode(), will.qos, retain=will.retain)
        return broker.client(config.mqtt.client_id, persistent=True, will=message)

    return Bridge(config, factory, clock, tasknotes=tasknotes)


@pytest.fixture
def bridge(
    broker: InMemoryBroker, clock: FakeClock, config: Config, tasknotes: FakeTaskNotes
) -> Bridge:
    return make_bridge(broker, clock, config, tasknotes)


@pytest.fixture
async def display(broker: InMemoryBroker) -> FakeMqttClient:
    client = broker.client("display", persistent=True)
    await client.connect()
    await client.subscribe(STATE_TOPIC.name, qos=1)
    return client


async def settle() -> None:
    for _ in range(10):
        await asyncio.sleep(0)


def listed(display: FakeMqttClient) -> list[tuple[TaskRef, ...]]:
    return [parse_state(m.payload).tasks for m in display.received() if m.topic == STATE_TOPIC.name]


def tasks_envelope(*tasks: dict[str, Any]) -> dict[str, Any]:
    return {"success": True, "data": {"tasks": list(tasks), "total": len(tasks)}}


def conditions(group: dict[str, Any]) -> list[tuple[str, str, Any]]:
    found: list[tuple[str, str, Any]] = []
    for child in group["children"]:
        if child["type"] == "group":
            found.extend(conditions(child))
        else:
            found.append((child["property"], child["operator"], child["value"]))
    return found


async def test_idle_state_lists_todays_tasks(
    bridge: Bridge, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    tasknotes.stub(
        *QUERY,
        tasks_envelope(
            {"path": "Tasks/Write.md", "title": "Write report"},
            {"path": "Tasks/Call.md", "title": "Call back"},
        ),
    )
    task = asyncio.create_task(bridge.run())
    await settle()
    assert listed(display) == [
        (TaskRef("Tasks/Write.md", "Write report"), TaskRef("Tasks/Call.md", "Call back"))
    ]
    task.cancel()


async def test_query_asks_for_open_unarchived_tasks_due_or_scheduled_today(
    bridge: Bridge, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    tasknotes.stub(*QUERY, tasks_envelope())
    task = asyncio.create_task(bridge.run())
    await settle()
    body = tasknotes.calls_to(*QUERY)[0].body
    assert body is not None
    assert body["type"] == "group"
    assert body["conjunction"] == "and"
    found = conditions(body)
    assert ("status.isCompleted", "is-not-checked", None) in found
    assert ("archived", "is-not-checked", None) in found
    assert ("due", "is", "2026-01-05") in found
    assert ("scheduled", "is", "2026-01-05") in found
    task.cancel()


async def test_a_failure_keeps_the_previous_list_and_is_reported(
    bridge: Bridge,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    display: FakeMqttClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    tasknotes.stub(
        *QUERY,
        tasks_envelope({"path": "Tasks/Write.md", "title": "Write report"}),
        {"success": False, "error": "boom"},
    )
    task = asyncio.create_task(bridge.run())
    await settle()
    display.received()
    with caplog.at_level(logging.WARNING):
        await clock.advance(10)
    assert listed(display) == [(TaskRef("Tasks/Write.md", "Write report"),)]
    assert "boom" in caplog.text
    assert not task.done()
    task.cancel()


async def test_a_failure_before_any_success_lists_nothing(
    bridge: Bridge, display: FakeMqttClient
) -> None:
    task = asyncio.create_task(bridge.run())
    await settle()
    assert listed(display) == [()]
    task.cancel()


async def test_without_a_tasknotes_api_the_list_stays_empty(
    broker: InMemoryBroker, clock: FakeClock, config: Config, display: FakeMqttClient
) -> None:
    task = asyncio.create_task(make_bridge(broker, clock, config, None).run())
    await settle()
    assert listed(display) == [()]
    task.cancel()


@pytest.fixture
def central_time(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Local time is US Central; the clock's 09:00 UTC is 03:00 on 2026-01-05 there."""
    monkeypatch.setenv("TZ", "America/Chicago")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def last_state(display: FakeMqttClient) -> State:
    return [parse_state(m.payload) for m in display.received() if m.topic == STATE_TOPIC.name][-1]


def scheduled(path: str, title: str, when: str, **extra: Any) -> dict[str, Any]:
    return {"path": path, "title": title, "scheduled": when, **extra}


@pytest.mark.usefixtures("central_time")
async def test_tasks_scheduled_at_a_time_today_join_the_agenda(
    bridge: Bridge, tasknotes: FakeTaskNotes, display: FakeMqttClient, config: Config
) -> None:
    settings = config.vault.path / ".obsidian/plugins/tasknotes/data.json"
    settings.parent.mkdir(parents=True)
    settings.write_text('{"pomodoroWorkDuration": 50}', encoding="utf-8")
    tasknotes.stub(
        *QUERY,
        tasks_envelope(
            scheduled("Tasks/Docs.md", "Follow up on docs", "2026-01-05T13:30", timeEstimate=45),
            scheduled("Tasks/Call.md", "Call back", "2026-01-05T09:00"),
            scheduled("Tasks/Zoned.md", "Zoned", "2026-01-05T21:15:00Z"),
            scheduled("Tasks/Late.md", "Late", "2026-01-05T23:45", timeEstimate=60),
            scheduled("Tasks/Day.md", "All day", "2026-01-05"),
            scheduled("Tasks/Other.md", "Another day", "2026-01-06T10:00"),
            scheduled("Tasks/Bad.md", "Bad time", "2026-01-05Tlater"),
            scheduled("Tasks/Worse.md", "Worse time", "2026-01-05T25:99"),
            scheduled("Tasks/Zero.md", "No estimate", "2026-01-05T11:00", timeEstimate=0),
            {"path": "Tasks/Due.md", "title": "Only due", "due": "2026-01-05"},
        ),
    )
    task = asyncio.create_task(bridge.run())
    await settle()

    def block(title: str, start: str, end: str, path: str) -> AgendaItem:
        return AgendaItem(AgendaKind.TIME_BLOCK, title, start, end, task_id=path)

    state = last_state(display)
    # Without a time estimate a Task lasts one Pomodoro, TaskNotes' own work length (50 here).
    assert state.agenda == (
        block("Call back", "09:00", "09:50", "Tasks/Call.md"),
        block("No estimate", "11:00", "11:50", "Tasks/Zero.md"),
        block("Follow up on docs", "13:30", "14:15", "Tasks/Docs.md"),
        block("Zoned", "15:15", "16:05", "Tasks/Zoned.md"),  # 21:15 UTC is 15:15 Central
        block("Late", "23:45", "23:59", "Tasks/Late.md"),  # the agenda ends at midnight
    )
    assert len(state.tasks) == 10  # every one is still startable from the Tasks Page
    task.cancel()


@pytest.mark.usefixtures("central_time")
async def test_a_failed_query_keeps_the_scheduled_tasks_already_shown(
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    tasknotes.stub(
        *QUERY,
        tasks_envelope(scheduled("Tasks/Docs.md", "Docs", "2026-01-05T13:30")),
        {"success": False, "error": "boom"},
    )
    task = asyncio.create_task(bridge.run())
    await settle()
    display.received()
    await clock.advance(10)

    [item] = last_state(display).agenda
    # No TaskNotes settings file: the length is TaskNotes' default Pomodoro, 25 minutes.
    assert (item.title, item.end, item.task_id) == ("Docs", "13:55", "Tasks/Docs.md")
    task.cancel()
