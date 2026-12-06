"""The idle State lists today's Tasks, queried from TaskNotes through the harness fake."""

import asyncio
import logging
from pathlib import Path
from typing import Any

import pytest
from harness import FakeClock, FakeMqttClient, FakeTaskNotes, InMemoryBroker, Message

from heads_down.bridge import Bridge, Will
from heads_down.config import Config, MqttConfig, TaskNotesConfig, VaultConfig
from heads_down.contract import STATE_TOPIC, TaskRef, parse_state

QUERY = ("POST", "/api/tasks/query")


@pytest.fixture
def config(tmp_path: Path) -> Config:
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
    )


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
            {"id": "Tasks/Write.md", "title": "Write report"},
            {"id": "Tasks/Call.md", "title": "Call back"},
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
    assert ("status.isCompleted", "is", False) in found
    assert ("archived", "is", False) in found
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
        tasks_envelope({"id": "Tasks/Write.md", "title": "Write report"}),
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
