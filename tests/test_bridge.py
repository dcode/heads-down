import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest
from harness import FakeClock, FakeMqttClient, FakeTaskNotes, InMemoryBroker, Message

from heads_down.bridge import Bridge, Will
from heads_down.config import Config, MqttConfig, TaskNotesConfig, VaultConfig
from heads_down.contract import (
    BRIDGE_OFFLINE,
    BRIDGE_ONLINE,
    BRIDGE_TOPIC,
    COMMAND_TOPIC,
    FINISHED_TOPIC,
    HEARTBEAT_TOPIC,
    STATE_TOPIC,
    Command,
    CommandName,
    Mode,
    parse_state,
)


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
    await client.subscribe(BRIDGE_TOPIC.name, qos=1)
    await client.subscribe(STATE_TOPIC.name, qos=1)
    await client.subscribe(HEARTBEAT_TOPIC.name, qos=0)
    return client


async def settle() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


async def test_publishes_retained_online_on_connect(
    bridge: Bridge, broker: InMemoryBroker, display: FakeMqttClient
) -> None:
    task = asyncio.create_task(bridge.run())
    await settle()
    online = broker.retained[BRIDGE_TOPIC.name]
    assert online.payload == BRIDGE_ONLINE.encode()
    assert online.qos == BRIDGE_TOPIC.qos
    task.cancel()


async def test_unclean_drop_publishes_the_offline_will(
    bridge: Bridge, broker: InMemoryBroker, display: FakeMqttClient
) -> None:
    task = asyncio.create_task(bridge.run())
    await settle()
    display.received()
    await bridge.client.drop()
    will = broker.retained[BRIDGE_TOPIC.name]
    assert will.payload == BRIDGE_OFFLINE.encode()
    assert will.qos == BRIDGE_TOPIC.qos
    assert [m.payload for m in display.received()] == [BRIDGE_OFFLINE.encode()]
    task.cancel()


async def test_serves_commands_and_accepts_finished_messages_at_qos_1(
    bridge: Bridge, broker: InMemoryBroker, display: FakeMqttClient
) -> None:
    task = asyncio.create_task(bridge.run())
    await settle()
    display.received()
    await display.publish(FINISHED_TOPIC.name, "y", qos=1)
    await settle()
    assert display.received() == []

    command = Command(CommandName.DISMISS, datetime(2026, 1, 5, 9, 0, tzinfo=UTC))
    await display.publish(COMMAND_TOPIC.name, command.to_json(), qos=1)
    await settle()

    assert [m.topic for m in display.received()] == [STATE_TOPIC.name]
    task.cancel()


async def test_publishes_idle_state_straight_away(
    bridge: Bridge, clock: FakeClock, display: FakeMqttClient
) -> None:
    task = asyncio.create_task(bridge.run())
    await settle()
    states = [m for m in display.received() if m.topic == STATE_TOPIC.name]
    assert len(states) == 1
    state = parse_state(states[0].payload)
    assert state.mode is Mode.IDLE
    assert state.sent_at == clock.now()
    task.cancel()


async def test_heartbeat_at_the_configured_interval(
    bridge: Bridge, clock: FakeClock, broker: InMemoryBroker, display: FakeMqttClient
) -> None:
    task = asyncio.create_task(bridge.run())
    await settle()
    display.received()

    await clock.advance(9)
    assert display.received() == []

    await clock.advance(1)
    first = display.received()
    heartbeats = [m for m in first if m.topic == HEARTBEAT_TOPIC.name]
    states = [m for m in first if m.topic == STATE_TOPIC.name]
    assert len(heartbeats) == 1
    assert heartbeats[0].qos == HEARTBEAT_TOPIC.qos
    assert [parse_state(m.payload).mode for m in states] == [Mode.IDLE]
    assert parse_state(states[0].payload).sent_at == datetime(2026, 1, 5, 9, 0, 10, tzinfo=UTC)

    await clock.advance(10)
    assert len([m for m in display.received() if m.topic == HEARTBEAT_TOPIC.name]) == 1
    task.cancel()


async def test_clean_stop_says_offline_then_disconnects(
    bridge: Bridge, broker: InMemoryBroker, display: FakeMqttClient
) -> None:
    task = asyncio.create_task(bridge.run())
    await settle()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert broker.retained[BRIDGE_TOPIC.name].payload == BRIDGE_OFFLINE.encode()
    assert not bridge.client.connected
