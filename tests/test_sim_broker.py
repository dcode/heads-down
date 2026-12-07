"""The fake broker, driven by the Bridge's real MQTT client over TLS on the loopback interface."""

import asyncio
import ssl
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from heads_down import sim_broker
from heads_down.bridge import Will
from heads_down.config import MqttConfig
from heads_down.contract import Command, CommandName
from heads_down.mqtt import AioMqttClient, IncomingMessage, build_client
from heads_down.sim_bridge import serve_http
from heads_down.sim_broker import FakeBroker

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
WILL = Will("focus/desk/bridge", "offline", qos=1, retain=True)
PAUSE = Command(CommandName.PAUSE, T0).to_json().encode()

type RawClient = tuple[asyncio.StreamReader, asyncio.StreamWriter]


@pytest.fixture(scope="module")
def certificates(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path, Path]:
    return sim_broker.ensure_certificates(tmp_path_factory.mktemp("certs"))


class Rig:
    """A running broker and a way to connect Bridge clients to it."""

    def __init__(self, broker: FakeBroker, port: int, ca: Path) -> None:
        self.broker = broker
        self.port = port
        self.ca = ca
        self.now = T0

    def client(
        self, keepalive_s: int = 15, client_id: str = "test", will: Will = WILL
    ) -> AioMqttClient:
        config = MqttConfig(
            host="localhost",
            port=self.port,
            username="bridge",
            password="anything",  # noqa: S106 - the fake accepts any password
            ca_file=self.ca,
            client_id=client_id,
            keepalive_s=keepalive_s,
        )
        return build_client(config, will)

    def display(self) -> AioMqttClient:
        """A second display with its own client id and a will nobody listens to."""
        return self.client(
            client_id="display", will=Will("focus/desk/display", "gone", qos=0, retain=False)
        )

    def get(self) -> tuple[int, str]:
        return self.broker.handle_http("GET", "/state", b"")


async def until(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(5):
        while not condition():  # noqa: ASYNC110 - the broker has no event to wait on
            await asyncio.sleep(0.01)


@pytest.fixture
async def rig(certificates: tuple[Path, Path, Path]) -> AsyncIterator[Rig]:
    ca, cert, key = certificates
    broker = FakeBroker()
    context = sim_broker.server_context(cert, key)
    server = await asyncio.start_server(broker.serve_mqtt, "127.0.0.1", 0, ssl=context)
    rig = Rig(broker, server.sockets[0].getsockname()[1], ca)
    broker.clock = lambda: rig.now
    async with server:
        yield rig


async def test_state_reaches_the_simulator_until_the_bridge_goes_quiet(rig: Rig) -> None:
    assert rig.get() == (503, "offline")
    client = rig.client()
    await client.connect()
    await client.publish("focus/desk/bridge", "online", qos=1, retain=True)
    assert rig.get() == (204, "")
    large = '{"padding": "' + "x" * 300 + '"}'
    await client.publish("focus/desk/state", large, qos=1, retain=True)
    await client.publish("focus/desk/heartbeat", "1")
    await until(lambda: rig.get() == (200, large))
    rig.now += timedelta(seconds=60)
    assert rig.get() == (204, "")
    await client.disconnect()


async def test_commands_wait_for_the_bridge_and_then_flow(rig: Rig) -> None:
    assert rig.broker.handle_http("POST", "/command", PAUSE) == (202, "")
    client = rig.client()
    await client.connect()
    await client.subscribe("focus/desk/command", qos=1)
    messages = client.messages()
    async with asyncio.timeout(5):
        assert (await anext(messages)).payload == PAUSE
        rig.broker.handle_http("POST", "/command", PAUSE)
        assert (await anext(messages)).topic == "focus/desk/command"
    await client.disconnect()


async def test_messages_are_routed_between_two_clients_by_topic(rig: Rig) -> None:
    bridge, display = rig.client(), rig.display()
    await bridge.connect()
    await display.connect()
    await bridge.subscribe("focus/desk/command", qos=1)
    await display.subscribe("focus/desk/state", qos=1)
    await display.subscribe("focus/desk/heartbeat")
    to_bridge, to_display = bridge.messages(), display.messages()
    await bridge.publish("focus/desk/heartbeat", "1")
    await bridge.publish("focus/desk/state", '{"n": 1}', qos=1)
    await display.publish("focus/desk/command", PAUSE.decode(), qos=1)
    async with asyncio.timeout(5):
        assert await anext(to_display) == IncomingMessage("focus/desk/heartbeat", b"1")
        assert await anext(to_display) == IncomingMessage("focus/desk/state", b'{"n": 1}')
        assert await anext(to_bridge) == IncomingMessage("focus/desk/command", PAUSE)
    await bridge.disconnect()
    await display.disconnect()


async def test_pings_keep_an_idle_connection_open(rig: Rig) -> None:
    client = rig.client(keepalive_s=1)
    await client.connect()
    await client.publish("focus/desk/bridge", "online", qos=1, retain=True)
    await asyncio.sleep(2.5)
    assert rig.get() == (204, "")
    await client.disconnect()


async def test_a_subscriber_receives_the_retained_state_and_bridge_status(rig: Rig) -> None:
    bridge = rig.client()
    await bridge.connect()
    await bridge.publish("focus/desk/bridge", "online", qos=1, retain=True)
    await bridge.publish("focus/desk/state", '{"n": 1}', qos=1, retain=True)
    await bridge.publish("focus/desk/state", '{"n": 2}', qos=1, retain=True)
    await bridge.publish("focus/desk/command", PAUSE.decode(), qos=1)
    await until(lambda: rig.get() == (200, '{"n": 2}'))
    display = rig.display()
    await display.connect()
    await display.subscribe("focus/desk/bridge", qos=1)
    await display.subscribe("focus/desk/state", qos=1)
    messages = display.messages()
    async with asyncio.timeout(5):
        received = {await anext(messages), await anext(messages)}
    assert received == {
        IncomingMessage("focus/desk/bridge", b"online"),
        IncomingMessage("focus/desk/state", b'{"n": 2}'),
    }
    await display.disconnect()
    await bridge.disconnect()


async def test_an_empty_retained_message_clears_the_retained_one(rig: Rig) -> None:
    bridge = rig.client()
    await bridge.connect()
    await bridge.publish("focus/desk/state", '{"n": 1}', qos=1, retain=True)
    await bridge.publish("focus/desk/state", "", qos=1, retain=True)
    display = rig.display()
    await display.connect()
    await display.subscribe("focus/desk/state", qos=1)
    await display.subscribe("focus/desk/heartbeat")
    messages = display.messages()
    await bridge.publish("focus/desk/heartbeat", "1")
    async with asyncio.timeout(5):
        assert await anext(messages) == IncomingMessage("focus/desk/heartbeat", b"1")
    await display.disconnect()
    await bridge.disconnect()


async def raw_connect(rig: Rig, flags: int, client_id: bytes, rest: bytes = b"") -> RawClient:
    """Connect with hand-built CONNECT flags, for what the real client can't do on purpose."""
    reader, writer = await asyncio.open_connection(
        "localhost", rig.port, ssl=ssl.create_default_context(cafile=rig.ca)
    )
    body = b"\x00\x04MQTT\x04" + bytes([flags]) + b"\x00\x00"
    body += len(client_id).to_bytes(2) + client_id + rest
    writer.write(sim_broker.encode(sim_broker.CONNECT, body))
    return reader, writer


async def test_last_will_is_delivered_when_a_client_drops(rig: Rig) -> None:
    display = rig.display()
    await display.connect()
    await display.subscribe("focus/desk/bridge", qos=1)
    messages = display.messages()
    will = b"\x00\x11focus/desk/bridge\x00\x07offline"
    reader, writer = await raw_connect(rig, 0x2C, b"bridge", will)  # will, QoS 1, retained
    assert (await sim_broker.read_packet(reader))[0] == sim_broker.CONNACK
    writer.close()
    async with asyncio.timeout(5):
        assert await anext(messages) == IncomingMessage("focus/desk/bridge", b"offline")
    assert rig.get() == (503, "offline")
    await display.disconnect()


async def test_a_persistent_session_holds_qos_1_messages_while_its_client_is_away(
    rig: Rig,
) -> None:
    display = rig.display()
    await display.connect()
    await display.subscribe("focus/desk/+", qos=1)
    await display.disconnect()
    bridge = rig.client()
    await bridge.connect()
    await bridge.publish("focus/desk/heartbeat", "1")  # QoS 0: not held
    await bridge.publish("focus/desk/finished", "first", qos=1)
    await bridge.publish("focus/desk/finished", "second", qos=1)
    display = rig.display()
    await display.connect()  # no new subscription: the session kept it
    messages = display.messages()
    async with asyncio.timeout(5):
        assert await anext(messages) == IncomingMessage("focus/desk/finished", b"first")
        assert await anext(messages) == IncomingMessage("focus/desk/finished", b"second")
    await display.disconnect()
    await bridge.disconnect()


def subscribe_packet(topic_filter: bytes) -> bytes:
    body = b"\x00\x01" + len(topic_filter).to_bytes(2) + topic_filter + b"\x01"
    return sim_broker.encode(sim_broker.SUBSCRIBE, body, flags=0x02)


async def test_a_clean_session_is_forgotten_when_its_client_leaves(rig: Rig) -> None:
    reader, writer = await raw_connect(rig, 0x02, b"once")  # clean session
    assert await sim_broker.read_packet(reader) == (sim_broker.CONNACK, 0, b"\x00\x00")
    writer.write(subscribe_packet(b"focus/desk/state"))
    assert (await sim_broker.read_packet(reader))[0] == sim_broker.SUBACK
    writer.write(sim_broker.encode(sim_broker.DISCONNECT))
    await reader.read()
    reader, writer = await raw_connect(rig, 0x00, b"once")
    assert await sim_broker.read_packet(reader) == (sim_broker.CONNACK, 0, b"\x00\x00")
    writer.close()


async def test_a_reconnecting_client_takes_its_session_over(rig: Rig) -> None:
    old_reader, old_writer = await raw_connect(rig, 0x00, b"display")
    await sim_broker.read_packet(old_reader)
    old_writer.write(subscribe_packet(b"focus/desk/state"))
    await sim_broker.read_packet(old_reader)
    reader, writer = await raw_connect(rig, 0x00, b"display")
    assert await sim_broker.read_packet(reader) == (sim_broker.CONNACK, 0, b"\x01\x00")
    old_writer.close()
    bridge = rig.client()
    await bridge.connect()
    await bridge.publish("focus/desk/state", "{}", qos=1)
    kind, _, body = await sim_broker.read_packet(reader)
    assert (kind, body) == (sim_broker.PUBLISH, b"\x00\x10focus/desk/state\x00\x01{}")
    writer.close()
    await bridge.disconnect()


@pytest.mark.parametrize(
    ("topic_filter", "topic", "expected"),
    [
        ("focus/desk/state", "focus/desk/state", True),
        ("focus/desk/state", "focus/desk/command", False),
        ("focus/+/state", "focus/desk/state", True),
        ("focus/#", "focus/desk/state", True),
        ("focus/desk/#", "focus/desk", True),
        ("focus/desk/state", "focus/desk", False),
        ("focus/desk", "focus/desk/state", False),
    ],
)
def test_topic_filters(topic_filter: str, topic: str, *, expected: bool) -> None:
    assert sim_broker.matches(topic_filter, topic) is expected


@pytest.mark.parametrize(
    "first",
    [
        sim_broker.encode(sim_broker.PINGREQ),
        sim_broker.encode(sim_broker.CONNECT, b"\x00\x04MQTT\x04\x00\x00\x00\x00\x01a")
        + sim_broker.encode(sim_broker.PUBACK, b"\x00\x01")
        + sim_broker.encode(sim_broker.DISCONNECT),
    ],
)
async def test_connection_ends_cleanly(first: bytes) -> None:
    server = await asyncio.start_server(FakeBroker().serve_mqtt, "127.0.0.1", 0)
    async with server:
        reader, writer = await asyncio.open_connection(*server.sockets[0].getsockname())
        writer.write(first)
        async with asyncio.timeout(5):
            await reader.read()
        writer.close()


@pytest.mark.parametrize(
    ("method", "path", "body", "status"),
    [
        ("POST", "/command", b"nonsense", 400),
        ("POST", "/finished", b"nonsense", 400),
        ("GET", "/nope", b"", 404),
    ],
)
def test_bad_requests(method: str, path: str, body: bytes, status: int) -> None:
    assert FakeBroker().handle_http(method, path, body)[0] == status


async def test_serve_http_answers_over_a_socket() -> None:
    server = await serve_http(FakeBroker().handle_http, "127.0.0.1", 0)
    async with server:
        reader, writer = await asyncio.open_connection(*server.sockets[0].getsockname())
        writer.write(b"GET /state HTTP/1.1\r\n\r\n")
        assert b"503" in await reader.read()
        writer.close()


def test_certificates_are_reused(certificates: tuple[Path, Path, Path]) -> None:
    before = certificates[0].read_bytes()
    assert sim_broker.ensure_certificates(certificates[0].parent) == certificates
    assert certificates[0].read_bytes() == before


def test_parse_args() -> None:
    options = sim_broker.parse_args(["--mqtt-port", "1", "--http-port", "2", "--cert-dir", "x"])
    assert options == sim_broker.Options(1, 2, Path("x"))
    assert sim_broker.parse_args([]) == sim_broker.Options()


@pytest.mark.parametrize("interrupted", [False, True])
def test_main(interrupted: bool) -> None:
    seen: list[sim_broker.Options] = []

    async def runner(options: sim_broker.Options) -> None:
        seen.append(options)
        if interrupted:
            raise KeyboardInterrupt

    assert sim_broker.main([], runner=runner) == 0
    assert seen == [sim_broker.Options()]


async def test_long_packets_round_trip() -> None:
    reader = asyncio.StreamReader()
    reader.feed_data(sim_broker.encode(sim_broker.PUBLISH, b"x" * 300))
    assert await sim_broker.read_packet(reader) == (sim_broker.PUBLISH, 0, b"x" * 300)


def test_default_clock_is_aware() -> None:
    assert FakeBroker().clock().tzinfo is UTC
