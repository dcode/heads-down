"""Focus: start, pause and resume a Pomodoro, driven through the Bridge boundary."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from harness import FakeClock, FakeMqttClient, FakeTaskNotes, InMemoryBroker, Message, WebhookSender
from harness.tasknotes import sign

from heads_down.bridge import Bridge, Will
from heads_down.config import Config, MqttConfig, TaskNotesConfig, VaultConfig
from heads_down.contract import (
    COMMAND_TOPIC,
    STATE_TOPIC,
    Command,
    CommandName,
    Mode,
    State,
    TimerStatus,
    parse_state,
)

if TYPE_CHECKING:
    from heads_down.webhook import WebhookHandler

TASK = "Tasks/Write report.md"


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


async def settle() -> None:
    for _ in range(10):
        await asyncio.sleep(0)


def running(remaining_s: int, task: str = TASK, *, live: bool = True) -> dict[str, object]:
    return {
        "success": True,
        "data": {
            "isRunning": live,
            "timeRemaining": remaining_s,
            "currentSession": {"taskPath": task, "plannedDuration": 25, "type": "work"},
        },
    }


NO_POMODORO: dict[str, object] = {
    "success": True,
    "data": {"isRunning": False, "timeRemaining": 1500, "currentSession": None},
}


async def send(
    display: FakeMqttClient, clock: FakeClock, name: CommandName, task_id: str | None = None
) -> None:
    command = Command(name, clock.now(), task_id)
    await display.publish(COMMAND_TOPIC.name, command.to_json(), COMMAND_TOPIC.qos)
    await settle()


def last_state(display: FakeMqttClient) -> State:
    states = [m for m in display.received() if m.topic == STATE_TOPIC.name]
    return parse_state(states[-1].payload)


async def test_start_command_starts_a_pomodoro_and_publishes_focus_with_ends_at(
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    tasknotes.stub("GET", "/api/pomodoro/status", NO_POMODORO)
    task = asyncio.create_task(bridge.run())
    await settle()
    display.received()
    tasknotes.stub_ok("POST", "/api/pomodoro/start")
    tasknotes.stub("GET", "/api/pomodoro/status", running(1500))

    await send(display, clock, CommandName.START_POMODORO, TASK)

    assert [c.body for c in tasknotes.calls_to("POST", "/api/pomodoro/start")] == [{"taskId": TASK}]
    state = last_state(display)
    assert state.mode is Mode.FOCUS
    assert state.task is not None
    assert state.task.id == TASK
    assert state.timer is not None
    assert state.timer.duration_s == 1500
    assert state.timer.ends_at == clock.now() + timedelta(seconds=1500)
    task.cancel()


def paused(remaining_s: int) -> dict[str, object]:
    return running(remaining_s, live=False)


async def start_running(
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> asyncio.Task[None]:
    tasknotes.stub("GET", "/api/pomodoro/status", running(1500))
    task = asyncio.create_task(bridge.run())
    await settle()
    display.received()
    return task


async def test_pause_command_pauses_taskNotes_and_publishes_remaining_time(  # noqa: N802
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task = await start_running(bridge, clock, tasknotes, display)
    await clock.advance(1)  # no poll disturbance: poll stub still says running
    tasknotes.stub_ok("POST", "/api/pomodoro/pause")
    tasknotes.stub("GET", "/api/pomodoro/status", paused(1200))

    await send(display, clock, CommandName.PAUSE)

    assert len(tasknotes.calls_to("POST", "/api/pomodoro/pause")) == 1
    state = last_state(display)
    assert state.mode is Mode.FOCUS
    assert state.timer is not None
    assert state.timer.status is TimerStatus.PAUSED
    assert state.timer.remaining_s == 1200
    assert state.timer.ends_at is None
    task.cancel()


async def test_resume_command_resumes_taskNotes_and_publishes_a_new_ends_at(  # noqa: N802
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    tasknotes.stub("GET", "/api/pomodoro/status", paused(1200))
    task = asyncio.create_task(bridge.run())
    await settle()
    display.received()
    tasknotes.stub_ok("POST", "/api/pomodoro/resume")
    tasknotes.stub("GET", "/api/pomodoro/status", running(1200))

    await send(display, clock, CommandName.RESUME)

    assert len(tasknotes.calls_to("POST", "/api/pomodoro/resume")) == 1
    state = last_state(display)
    assert state.timer is not None
    assert state.timer.status is TimerStatus.RUNNING
    assert state.timer.ends_at == clock.now() + timedelta(seconds=1200)
    task.cancel()


@pytest.mark.parametrize(
    ("status", "name", "task_id"),
    [
        (NO_POMODORO, CommandName.PAUSE, None),
        (NO_POMODORO, CommandName.RESUME, None),
        (running(900), CommandName.RESUME, None),
        (paused(900), CommandName.PAUSE, None),
        (running(900), CommandName.START_POMODORO, "Tasks/Other.md"),
        (NO_POMODORO, CommandName.DISMISS, None),
    ],
)
async def test_a_command_that_does_not_fit_the_mode_is_ignored_and_state_republished(  # noqa: PLR0913, PLR0917
    bridge: Bridge,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    display: FakeMqttClient,
    status: dict[str, object],
    name: CommandName,
    task_id: str | None,
) -> None:
    tasknotes.stub("GET", "/api/pomodoro/status", status)
    task = asyncio.create_task(bridge.run())
    await settle()
    before = last_state(display)

    await send(display, clock, name, task_id)

    assert [
        c for c in tasknotes.calls if c.path.startswith("/api/pomodoro/") and c.method == "POST"
    ] == []
    assert last_state(display).mode is before.mode
    task.cancel()


async def test_a_command_sent_while_the_link_was_not_live_is_ignored(
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    tasknotes.stub("GET", "/api/pomodoro/status", NO_POMODORO)
    task = asyncio.create_task(bridge.run())
    await settle()
    display.received()
    stale = Command(CommandName.START_POMODORO, clock.now() - timedelta(seconds=31), TASK)

    await display.publish(COMMAND_TOPIC.name, stale.to_json(), COMMAND_TOPIC.qos)
    await settle()

    assert tasknotes.calls_to("POST", "/api/pomodoro/start") == []
    assert last_state(display).mode is Mode.IDLE
    task.cancel()


async def test_polling_picks_up_a_pause_made_in_obsidian(
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task = await start_running(bridge, clock, tasknotes, display)
    tasknotes.stub("GET", "/api/pomodoro/status", paused(1300))

    await clock.advance(5)

    state = last_state(display)
    assert state.timer is not None
    assert state.timer.status is TimerStatus.PAUSED
    assert state.timer.remaining_s == 1300
    tasknotes.stub("GET", "/api/pomodoro/status", running(1300))

    await clock.advance(5)

    state = last_state(display)
    assert state.timer is not None
    assert state.timer.ends_at == clock.now() + timedelta(seconds=1300)
    task.cancel()


async def test_polling_does_not_republish_an_unchanged_pomodoro(
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task = await start_running(bridge, clock, tasknotes, display)
    tasknotes.stub("GET", "/api/pomodoro/status", running(1495))

    await clock.advance(5)

    assert display.received() == []
    task.cancel()


async def test_polling_notices_the_pomodoro_ending_and_survives_taskNotes_errors(  # noqa: N802
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task = await start_running(bridge, clock, tasknotes, display)
    tasknotes.stub("GET", "/api/pomodoro/status", {"success": False, "error": "down"})

    await clock.advance(5)

    assert display.received() == []
    tasknotes.stub("GET", "/api/pomodoro/status", NO_POMODORO)

    await clock.advance(5)

    assert last_state(display).mode is Mode.IDLE
    task.cancel()


async def registered_sender(tasknotes: FakeTaskNotes) -> WebhookSender:
    """A sender signing with the secret the Bridge registered."""
    (call,) = tasknotes.calls_to("POST", "/api/webhooks")
    assert call.body is not None
    return WebhookSender(call.body["secret"])


async def test_webhooks_are_registered_for_pomodoro_events_with_a_secret(
    bridge: Bridge, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    tasknotes.stub_ok("GET", "/api/webhooks", [])
    tasknotes.stub_ok("POST", "/api/webhooks")
    task = asyncio.create_task(bridge.run())
    await settle()

    (call,) = tasknotes.calls_to("POST", "/api/webhooks")
    assert call.body is not None
    assert call.body["url"] == "http://127.0.0.1:8765/webhook"
    assert call.body["events"] == [
        "pomodoro.started",
        "pomodoro.completed",
        "pomodoro.interrupted",
    ]
    assert len(call.body["secret"]) >= 32
    task.cancel()


async def test_an_earlier_registration_of_the_same_url_is_replaced(
    bridge: Bridge, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    old = {"id": "old", "url": "http://127.0.0.1:8765/webhook"}
    other = {"id": "other", "url": "http://elsewhere.invalid/hook"}
    tasknotes.stub_ok("GET", "/api/webhooks", {"webhooks": [old, other]})
    tasknotes.stub_ok("DELETE", "/api/webhooks/old")
    tasknotes.stub_ok("POST", "/api/webhooks")
    task = asyncio.create_task(bridge.run())
    await settle()

    assert len(tasknotes.calls_to("DELETE", "/api/webhooks/old")) == 1
    assert tasknotes.calls_to("DELETE", "/api/webhooks/other") == []
    assert len(tasknotes.calls_to("POST", "/api/webhooks")) == 1
    task.cancel()


async def test_registration_is_retried_until_taskNotes_answers(  # noqa: N802
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task = asyncio.create_task(bridge.run())
    await settle()
    assert tasknotes.calls_to("POST", "/api/webhooks") == []
    tasknotes.stub_ok("GET", "/api/webhooks", [])
    tasknotes.stub_ok("POST", "/api/webhooks")

    await clock.advance(5)
    await clock.advance(5)

    assert len(tasknotes.calls_to("POST", "/api/webhooks")) == 1
    task.cancel()


async def serve_registered(
    bridge: Bridge, tasknotes: FakeTaskNotes, status: dict[str, object] = NO_POMODORO
) -> tuple[asyncio.Task[None], WebhookSender]:
    tasknotes.stub("GET", "/api/pomodoro/status", status)
    tasknotes.stub_ok("GET", "/api/webhooks", [])
    tasknotes.stub_ok("POST", "/api/webhooks")
    task = asyncio.create_task(bridge.run())
    await settle()
    return task, await registered_sender(tasknotes)


async def test_a_signed_started_webhook_switches_the_state_to_focus(
    bridge: Bridge, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task, sender = await serve_registered(bridge, tasknotes)
    display.received()
    tasknotes.stub("GET", "/api/pomodoro/status", running(1500))

    status = await sender.deliver(bridge.handle_webhook, "pomodoro.started", {"task": TASK})

    assert status == 200
    assert last_state(display).mode is Mode.FOCUS
    task.cancel()


async def test_a_signed_completed_webhook_returns_the_state_to_idle(
    bridge: Bridge, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task, sender = await serve_registered(bridge, tasknotes, running(1500))
    tasknotes.stub("GET", "/api/pomodoro/status", NO_POMODORO)
    display.received()

    for event in ("pomodoro.completed", "pomodoro.interrupted"):
        assert await sender.deliver(bridge.handle_webhook, event, {}) == 200

    assert last_state(display).mode is Mode.IDLE
    task.cancel()


async def test_unsigned_or_wrongly_signed_webhooks_are_rejected(
    bridge: Bridge, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task, sender = await serve_registered(bridge, tasknotes)
    display.received()
    calls_before = len(tasknotes.calls)
    body, headers = sender.build("pomodoro.started", {})
    del headers["X-TaskNotes-Signature"]
    forged_body, forged = WebhookSender("not-the-secret").build("pomodoro.started", {})
    tampered = body + b" "
    _, signed = sender.build("pomodoro.started", {})

    assert await bridge.handle_webhook(body, headers) == 401
    assert await bridge.handle_webhook(forged_body, forged) == 401
    assert await bridge.handle_webhook(tampered, signed) == 401
    assert len(tasknotes.calls) == calls_before
    assert display.received() == []
    task.cancel()


async def test_a_signed_webhook_that_is_not_json_or_not_pomodoro_news_changes_nothing(
    bridge: Bridge, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    task, sender = await serve_registered(bridge, tasknotes)
    calls_before = len(tasknotes.calls)
    garbage = b"not json"
    headers = {"X-TaskNotes-Signature": sign(sender.secret, garbage)}

    assert await bridge.handle_webhook(garbage, headers) == 400
    assert await sender.deliver(bridge.handle_webhook, "task.updated", {}) == 200
    assert len(tasknotes.calls) == calls_before
    task.cancel()


async def test_the_bridge_listens_for_webhooks_while_it_runs(
    broker: InMemoryBroker,
    clock: FakeClock,
    config: Config,
    tasknotes: FakeTaskNotes,
    display: FakeMqttClient,
) -> None:
    events: list[str] = []
    handlers: list[WebhookHandler] = []

    @asynccontextmanager
    async def listen(handler: WebhookHandler) -> AsyncGenerator[None]:
        handlers.append(handler)
        events.append("listening")
        try:
            yield
        finally:
            events.append("stopped")

    def factory(will: Will) -> FakeMqttClient:
        message = Message(will.topic, will.payload.encode(), will.qos, retain=will.retain)
        return broker.client(config.mqtt.client_id, persistent=True, will=message)

    bridge = Bridge(config, factory, clock, tasknotes=tasknotes, listen=listen)
    tasknotes.stub_ok("GET", "/api/webhooks", [])
    tasknotes.stub_ok("POST", "/api/webhooks")
    task = asyncio.create_task(bridge.run())
    await settle()
    assert events == ["listening"]
    sender = await registered_sender(tasknotes)

    assert await sender.deliver(handlers[0], "task.updated", {}) == 200

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert events == ["listening", "stopped"]


async def test_a_malformed_command_is_dropped_and_the_bridge_keeps_serving(
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    tasknotes.stub("GET", "/api/pomodoro/status", NO_POMODORO)
    task = asyncio.create_task(bridge.run())
    await settle()
    await display.publish(COMMAND_TOPIC.name, "not json", COMMAND_TOPIC.qos)
    tasknotes.stub_ok("POST", "/api/pomodoro/start")
    tasknotes.stub("GET", "/api/pomodoro/status", running(1500))
    display.received()

    await send(display, clock, CommandName.START_POMODORO, TASK)

    assert last_state(display).mode is Mode.FOCUS
    task.cancel()


async def test_a_refused_start_leaves_the_state_unchanged(
    bridge: Bridge, clock: FakeClock, tasknotes: FakeTaskNotes, display: FakeMqttClient
) -> None:
    tasknotes.stub("GET", "/api/pomodoro/status", NO_POMODORO)
    tasknotes.stub("POST", "/api/pomodoro/start", {"success": False, "error": "no such task"})
    task = asyncio.create_task(bridge.run())
    await settle()
    display.received()

    await send(display, clock, CommandName.START_POMODORO, TASK)

    assert last_state(display).mode is Mode.IDLE
    task.cancel()
