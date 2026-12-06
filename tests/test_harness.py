"""The harness itself, exercised through the same boundary the Bridge tests will use."""

import asyncio
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import pytest
from harness import (
    FakeClock,
    FakeTaskNotes,
    InMemoryBroker,
    Message,
    TempVault,
    WebhookSender,
    topic_matches,
)

from heads_down import contract
from heads_down.contract import (
    BRIDGE_OFFLINE,
    BRIDGE_ONLINE,
    Command,
    CommandName,
    Finished,
    Mode,
    State,
    TimerKind,
    parse_command,
    parse_finished,
    parse_state,
)


@pytest.mark.parametrize(
    ("topic_filter", "topic", "expected"),
    [
        ("focus/desk/state", "focus/desk/state", True),
        ("focus/desk/+", "focus/desk/state", True),
        ("focus/#", "focus/desk/state", True),
        ("focus/desk", "focus/desk/state", False),
        ("focus/desk/state/x", "focus/desk/state", False),
        ("focus/desk/state", "focus/desk/command", False),
    ],
)
def test_topic_matching(topic_filter: str, topic: str, expected: bool) -> None:
    assert topic_matches(topic_filter, topic) is expected


async def test_state_and_command_round_trip_through_the_broker(
    broker: InMemoryBroker, clock: FakeClock
) -> None:
    bridge = broker.client("bridge")
    display = broker.client("display")
    await bridge.connect()
    await display.connect()
    await display.subscribe(contract.STATE_TOPIC.name, qos=1)
    await bridge.subscribe(contract.COMMAND_TOPIC.name, qos=1)

    state = State(Mode.IDLE, clock.now())
    await bridge.publish(
        contract.STATE_TOPIC.name, state.to_json(), 1, retain=contract.STATE_TOPIC.retain
    )
    command = Command(CommandName.PAUSE, clock.now())
    await display.publish(contract.COMMAND_TOPIC.name, command.to_json(), 1)

    assert [parse_state(m.payload) for m in display.received()] == [state]
    assert [parse_command(m.payload) for m in bridge.received()] == [command]


async def test_retained_state_reaches_a_late_subscriber_and_can_be_cleared(
    broker: InMemoryBroker, clock: FakeClock
) -> None:
    bridge = broker.client("bridge")
    await bridge.connect()
    state = State(Mode.IDLE, clock.now())
    await bridge.publish("focus/desk/state", state.to_json(), 1, retain=True)

    late = broker.client("late")
    await late.connect()
    await late.subscribe("focus/desk/state", qos=1)
    (message,) = late.received()
    assert message.retain
    assert parse_state(message.payload) == state

    await bridge.publish("focus/desk/state", b"", 1, retain=True)
    other = broker.client("other")
    await other.connect()
    await other.subscribe("focus/desk/state")
    assert other.received() == []


async def test_clean_disconnect_discards_the_will_and_drop_publishes_it(
    broker: InMemoryBroker,
) -> None:
    will = Message(contract.BRIDGE_TOPIC.name, BRIDGE_OFFLINE.encode(), 1, retain=True)
    watcher = broker.client("watcher")
    await watcher.connect()
    await watcher.subscribe(contract.BRIDGE_TOPIC.name, qos=1)

    bridge = broker.client("bridge", will=will)
    await bridge.connect()
    assert bridge.connected
    await bridge.publish(contract.BRIDGE_TOPIC.name, BRIDGE_ONLINE, 1, retain=True)
    await bridge.disconnect()
    assert not bridge.connected
    assert [m.payload for m in watcher.received()] == [b"online"]

    await bridge.connect()
    await bridge.drop()
    assert [m.payload for m in watcher.received()] == [b"offline"]
    assert broker.retained[contract.BRIDGE_TOPIC.name].payload == b"offline"

    plain = broker.client("plain")
    await plain.connect()
    await plain.drop()
    assert watcher.received() == []


async def test_persistent_session_queues_qos1_while_away(broker: InMemoryBroker) -> None:
    bridge = broker.client("bridge", persistent=True)
    await bridge.connect()
    await bridge.subscribe(contract.FINISHED_TOPIC.name, qos=1)
    await bridge.disconnect()

    display = broker.client("display")
    await display.connect()
    done = Finished(
        TimerKind.POMODORO,
        datetime(2026, 1, 5, 9, tzinfo=UTC),
        datetime(2026, 1, 5, 9, 25, tzinfo=UTC),
    )
    await display.publish(contract.FINISHED_TOPIC.name, done.to_json(), 1)
    await display.publish(contract.FINISHED_TOPIC.name, done.to_json(), 0)

    await bridge.connect()
    assert [parse_finished(m.payload) for m in bridge.received()] == [done]
    assert bridge.received() == []

    fresh = broker.client("bridge", persistent=False)
    await fresh.connect()
    assert fresh.received() == []


async def test_messages_delivered_at_the_lower_of_the_two_qos_levels(
    broker: InMemoryBroker,
) -> None:
    sub = broker.client("sub")
    await sub.connect()
    await sub.subscribe("t", qos=0)
    pub = broker.client("pub")
    await pub.connect()
    await pub.publish("t", b"x", 1)
    assert [m.qos for m in sub.received()] == [0]
    assert [m.topic for m in broker.published] == ["t"]


async def test_clock_advances_and_wakes_sleepers_in_order(clock: FakeClock) -> None:
    woke: list[str] = []

    async def nap(name: str, seconds: float) -> None:
        await clock.sleep(seconds)
        woke.append(f"{name}@{clock.now():%H:%M:%S}")

    start = clock.now()
    tasks = [asyncio.create_task(nap("late", 20)), asyncio.create_task(nap("early", 5))]
    await asyncio.sleep(0)
    await clock.advance(10)
    assert woke == ["early@09:00:05"]
    await clock.advance(10)
    assert woke == ["early@09:00:05", "late@09:00:20"]
    assert clock.now() == start + timedelta(seconds=20)
    await asyncio.gather(*tasks)


async def test_tasknotes_records_calls_and_replays_stubs(tasknotes: FakeTaskNotes) -> None:
    tasknotes.stub_ok("post", "/api/pomodoro/start")
    tasknotes.stub(
        "GET",
        "/api/pomodoro/status",
        {"success": True, "data": {"state": "running"}},
        {"success": True, "data": {"state": "paused"}},
    )

    assert (await tasknotes.request("POST", "/api/pomodoro/start", {"taskId": "a"}))["success"]
    first = await tasknotes.request("GET", "/api/pomodoro/status")
    second = await tasknotes.request("GET", "/api/pomodoro/status")
    third = await tasknotes.request("GET", "/api/pomodoro/status")
    assert [r["data"]["state"] for r in (first, second, third)] == ["running", "paused", "paused"]
    assert tasknotes.calls_to("POST", "/api/pomodoro/start")[0].body == {"taskId": "a"}

    missing = await tasknotes.request("POST", "/api/pomodoro/stop")
    assert missing == {"success": False, "error": "no stub for POST /api/pomodoro/stop"}


async def test_webhook_delivery_is_signed_like_tasknotes(webhooks: WebhookSender) -> None:
    seen: list[tuple[bytes, dict[str, str]]] = []

    async def handler(body: bytes, headers: dict[str, str]) -> str:
        seen.append((body, headers))
        return "ok"

    assert await webhooks.deliver(handler, "pomodoro.started", {"task": {"path": "a"}}) == "ok"
    await webhooks.deliver(handler, "pomodoro.completed", {})
    body, headers = seen[0]
    expected = hmac.new(b"test-secret", body, hashlib.sha256).hexdigest()
    assert headers["X-TaskNotes-Signature"] == expected
    assert headers["X-TaskNotes-Event"] == "pomodoro.started"
    assert headers["X-TaskNotes-Delivery-ID"] != seen[1][1]["X-TaskNotes-Delivery-ID"]
    assert json.loads(body)["data"] == {"task": {"path": "a"}}


def test_vault_writes_meeting_and_daily_notes(vault: TempVault) -> None:
    timed = vault.write_meeting(
        "standup", "Standup", "2026-01-05T09:30", "2026-01-05T10:00", response="accepted"
    )
    adhoc = vault.write_meeting("chat", "Chat", "2026-01-05T11:00")
    daily = vault.write_daily("2026-01-05", [{"title": "Deep work", "startTime": "10:00"}])
    bare = vault.write_daily("2026-01-06")

    text = timed.read_text()
    assert text.startswith("---\n")
    assert text.endswith("---\n")
    assert 'end: "2026-01-05T10:00"' in text
    assert 'response: "accepted"' in text
    assert 'tags: ["meeting"]' in text
    assert "end:" not in adhoc.read_text()
    assert '"Deep work"' in daily.read_text()
    assert "timeblocks" not in bare.read_text()
    assert timed.is_relative_to(vault.root)
