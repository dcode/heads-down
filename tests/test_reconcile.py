"""Reconciling Pomodoros that finished while the Bridge was away, through the Bridge boundary."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from harness import FakeClock, FakeMqttClient, FakeTaskNotes, InMemoryBroker, Message, TempVault

from heads_down.bridge import Bridge, Will
from heads_down.contract import FINISHED_TOPIC, Finished, TimerKind

if TYPE_CHECKING:
    from heads_down.config import Config

TASK = "Tasks/Write report.md"
SESSIONS = ("GET", "/api/pomodoro/sessions")
START = datetime(2026, 1, 5, 8, 0, tzinfo=UTC)
END = START + timedelta(minutes=25)
NOTE = """---
# kept as written
title: Write report
tags:
  - task
status: open
---
Body line one.

Body line two.
"""
ENTRY = "startTime: '2026-01-05T08:00:00.000Z'"
MARKED = "description: 'heads-down:"

type MakeBridge = Callable[[], Bridge]


@pytest.fixture
def make_bridge(
    broker: InMemoryBroker, clock: FakeClock, config: Config, tasknotes: FakeTaskNotes
) -> MakeBridge:
    def make() -> Bridge:
        def factory(will: Will) -> FakeMqttClient:
            message = Message(will.topic, will.payload.encode(), will.qos, retain=will.retain)
            return broker.client(config.mqtt.client_id, persistent=True, will=message)

        return Bridge(config, factory, clock, tasknotes=tasknotes)

    return make


@pytest.fixture
async def display(broker: InMemoryBroker) -> FakeMqttClient:
    client = broker.client("display", persistent=True)
    await client.connect()
    return client


@pytest.fixture(autouse=True)
def quiet_tasknotes(tasknotes: FakeTaskNotes) -> None:
    tasknotes.stub_ok("GET", "/api/pomodoro/status", {"isRunning": False, "currentSession": None})
    tasknotes.stub_ok("POST", "/api/tasks/query", {"tasks": []})
    tasknotes.stub_ok("GET", "/api/webhooks", [])
    tasknotes.stub_ok("POST", "/api/webhooks")
    tasknotes.stub_ok(*SESSIONS, {"sessions": []})


async def settle() -> None:
    for _ in range(20):
        await asyncio.sleep(0)


def finished(
    task_id: str | None = TASK, kind: TimerKind = TimerKind.POMODORO, start: datetime = START
) -> Finished:
    return Finished(kind, start, start + timedelta(minutes=25), task_id)


async def send(display: FakeMqttClient, message: Finished | str) -> None:
    payload = message if isinstance(message, str) else message.to_json()
    await display.publish(FINISHED_TOPIC.name, payload, FINISHED_TOPIC.qos)
    await settle()


def session(task: str = TASK, start: datetime = START, end: datetime = END) -> dict[str, object]:
    return {
        "taskPath": task,
        "startTime": start.isoformat().replace("+00:00", "Z"),
        "endTime": end.isoformat().replace("+00:00", "Z"),
        "completed": True,
    }


def read(vault: TempVault) -> str:
    return (vault.root / TASK).read_text(encoding="utf-8")


async def test_an_uncovered_interval_is_recorded_as_a_marked_time_entry(
    make_bridge: MakeBridge, vault: TempVault, display: FakeMqttClient
) -> None:
    vault.write_task(TASK, NOTE)
    run = asyncio.create_task(make_bridge().run())
    await settle()

    await send(display, finished())

    text = read(vault)
    assert "timeEntries:" in text
    assert ENTRY in text
    assert "endTime: '2026-01-05T08:25:00.000Z'" in text
    assert "heads-down" in text
    run.cancel()


async def test_the_rest_of_the_note_is_preserved(
    make_bridge: MakeBridge, vault: TempVault, display: FakeMqttClient
) -> None:
    vault.write_task(TASK, NOTE)
    run = asyncio.create_task(make_bridge().run())
    await settle()

    await send(display, finished())

    text = read(vault)
    assert text.startswith("---\n# kept as written\ntitle: Write report\ntags:\n  - task\n")
    assert "status: open\ntimeEntries:" in text
    assert text.endswith("---\nBody line one.\n\nBody line two.\n")
    run.cancel()


async def test_an_existing_time_entries_list_is_appended_to(
    make_bridge: MakeBridge, vault: TempVault, display: FakeMqttClient
) -> None:
    note = NOTE.replace(
        "status: open\n",
        "status: open\ntimeEntries:\n  - startTime: '2026-01-04T08:00:00.000Z'\n"
        "    endTime: '2026-01-04T08:30:00.000Z'\n",
    )
    vault.write_task(TASK, note)
    run = asyncio.create_task(make_bridge().run())
    await settle()

    await send(display, finished())

    text = read(vault)
    assert "2026-01-04T08:00:00.000Z" in text
    assert text.count(ENTRY) == 1
    run.cancel()


async def test_an_interval_covered_by_a_session_is_ignored(
    make_bridge: MakeBridge, vault: TempVault, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    vault.write_task(TASK, NOTE)
    tasknotes.stub_ok(*SESSIONS, {"sessions": [session()]})
    run = asyncio.create_task(make_bridge().run())
    await settle()

    await send(display, finished())

    assert read(vault) == NOTE
    assert tasknotes.calls_to(*SESSIONS)
    run.cancel()


async def test_a_session_on_another_task_or_time_does_not_cover_it(
    make_bridge: MakeBridge, vault: TempVault, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    vault.write_task(TASK, NOTE)
    elsewhere = session(start=START + timedelta(hours=2), end=END + timedelta(hours=2))
    unreadable = {"taskPath": TASK, "startTime": "yesterday", "endTime": None}
    tasknotes.stub_ok(*SESSIONS, [session("Tasks/Other.md"), elsewhere, unreadable, "junk"])
    run = asyncio.create_task(make_bridge().run())
    await settle()

    await send(display, finished())

    assert read(vault).count(ENTRY) == 1
    run.cancel()


async def test_a_message_delivered_twice_records_one_entry(
    make_bridge: MakeBridge, vault: TempVault, display: FakeMqttClient
) -> None:
    vault.write_task(TASK, NOTE)
    run = asyncio.create_task(make_bridge().run())
    await settle()

    await send(display, finished())
    await send(display, finished())

    assert read(vault).count(ENTRY) == 1
    run.cancel()


async def test_a_message_redelivered_to_a_restarted_bridge_records_one_entry(
    make_bridge: MakeBridge, vault: TempVault, display: FakeMqttClient
) -> None:
    vault.write_task(TASK, NOTE)
    first = asyncio.create_task(make_bridge().run())
    await settle()
    await send(display, finished())
    first.cancel()
    await settle()

    second = asyncio.create_task(make_bridge().run())
    await settle()
    await send(display, finished())

    assert read(vault).count(ENTRY) == 1
    second.cancel()


async def test_a_finished_message_sent_while_the_bridge_was_away_is_recorded_on_return(
    make_bridge: MakeBridge, vault: TempVault, display: FakeMqttClient
) -> None:
    vault.write_task(TASK, NOTE)
    away = asyncio.create_task(make_bridge().run())
    await settle()
    away.cancel()
    await settle()
    await send(display, finished())
    assert ENTRY not in read(vault)

    back = asyncio.create_task(make_bridge().run())
    await settle()

    assert read(vault).count(ENTRY) == 1
    back.cancel()


async def test_an_interval_is_retried_when_the_sessions_cannot_be_read(
    make_bridge: MakeBridge,
    vault: TempVault,
    tasknotes: FakeTaskNotes,
    clock: FakeClock,
    display: FakeMqttClient,
) -> None:
    vault.write_task(TASK, NOTE)
    tasknotes.stub(*SESSIONS, {"success": False, "error": "down"})
    run = asyncio.create_task(make_bridge().run())
    await settle()

    await send(display, finished())
    await send(display, finished())
    assert ENTRY not in read(vault)

    tasknotes.stub_ok(*SESSIONS, {"sessions": []})
    await clock.advance(30)
    await settle()

    assert read(vault).count(ENTRY) == 1
    run.cancel()


@pytest.mark.parametrize(
    "case",
    ["break", "missing", "outside", "no-frontmatter", "broken-yaml", "not-a-mapping", "garbage"],
)
async def test_what_cannot_be_recorded_is_dropped_without_touching_the_vault(
    make_bridge: MakeBridge, vault: TempVault, display: FakeMqttClient, tmp_path: Path, case: str
) -> None:
    (tmp_path / "secret.md").write_text("---\ntitle: x\n---\n", encoding="utf-8")
    vault.write_task("Tasks/Plain.md", "no frontmatter\n")
    vault.write_task("Tasks/Broken.md", "---\n: : [\n---\n")
    vault.write_task("Tasks/List.md", "---\n- a\n---\n")
    run = asyncio.create_task(make_bridge().run())
    await settle()
    before = {p: p.read_bytes() for p in tmp_path.rglob("*.md")}

    message: Finished | str = {
        "break": finished(None, TimerKind.BREAK),
        "missing": finished("Tasks/Nope.md"),
        "outside": finished("../secret.md"),
        "no-frontmatter": finished("Tasks/Plain.md"),
        "broken-yaml": finished("Tasks/Broken.md"),
        "not-a-mapping": finished("Tasks/List.md"),
        "garbage": "not json",
    }[case]
    await send(display, message)

    assert {p: p.read_bytes() for p in tmp_path.rglob("*.md")} == before
    run.cancel()


async def test_one_pomodoro_reported_by_two_displays_records_one_entry(
    make_bridge: MakeBridge, vault: TempVault, display: FakeMqttClient
) -> None:
    vault.write_task(TASK, NOTE)
    run = asyncio.create_task(make_bridge().run())
    await settle()

    await send(display, finished())
    await send(display, finished(start=START + timedelta(seconds=3)))

    text = read(vault)
    assert text.count(MARKED) == 1
    assert ENTRY in text
    run.cancel()


async def test_two_separate_pomodoros_on_one_task_are_both_recorded(
    make_bridge: MakeBridge, vault: TempVault, display: FakeMqttClient
) -> None:
    vault.write_task(TASK, NOTE)
    run = asyncio.create_task(make_bridge().run())
    await settle()

    await send(display, finished())
    await send(display, finished(start=END))

    text = read(vault)
    assert text.count(MARKED) == 2
    assert "startTime: '2026-01-05T08:25:00.000Z'" in text
    run.cancel()


async def test_only_a_readable_overlapping_entry_the_bridge_wrote_covers_the_interval(
    make_bridge: MakeBridge, vault: TempVault, display: FakeMqttClient
) -> None:
    note = NOTE.replace(
        "status: open\n",
        "status: open\ntimeEntries:\n"
        "  - not an entry\n"
        "  - startTime: '2026-01-05T08:01:00.000Z'\n"
        "    endTime: '2026-01-05T08:20:00.000Z'\n"
        "    description: tracked by hand\n"
        "  - startTime: '2026-01-05T08:01:00.000Z'\n"
        "    endTime: later\n"
        "    description: 'heads-down: Pomodoro finished while the Bridge was away'\n",
    )
    vault.write_task(TASK, note)
    run = asyncio.create_task(make_bridge().run())
    await settle()

    await send(display, finished())

    assert read(vault).count(ENTRY) == 1
    run.cancel()


async def test_an_overlapping_stopped_early_entry_also_covers_the_interval(
    make_bridge: MakeBridge, vault: TempVault, display: FakeMqttClient
) -> None:
    note = NOTE.replace(
        "status: open\n",
        "status: open\ntimeEntries:\n"
        "  - startTime: '2026-01-05T08:00:00.000Z'\n"
        "    endTime: '2026-01-05T08:10:00.000Z'\n"
        "    description: 'heads-down: Pomodoro stopped early'\n",
    )
    vault.write_task(TASK, note)
    run = asyncio.create_task(make_bridge().run())
    await settle()

    await send(display, finished())

    assert read(vault) == note
    run.cancel()
