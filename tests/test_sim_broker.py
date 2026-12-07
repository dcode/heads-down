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
from heads_down.mqtt import AioMqttClient, build_client
from heads_down.sim_bridge import serve_http
from heads_down.sim_broker import FakeBroker

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
WILL = Will("focus/desk/bridge", "offline", qos=1, retain=True)
PAUSE = Command(CommandName.PAUSE, T0).to_json().encode()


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

    def client(self, keepalive_s: int = 15) -> AioMqttClient:
        config = MqttConfig(
            host="localhost",
            port=self.port,
            username="bridge",
            password="anything",  # noqa: S106 - the fake accepts any password
            ca_file=self.ca,
            client_id="test",
            keepalive_s=keepalive_s,
        )
        return build_client(config, WILL)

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


async def test_pings_keep_an_idle_connection_open(rig: Rig) -> None:
    client = rig.client(keepalive_s=1)
    await client.connect()
    await client.publish("focus/desk/bridge", "online", qos=1, retain=True)
    await asyncio.sleep(2.5)
    assert rig.get() == (204, "")
    await client.disconnect()


async def test_last_will_is_published_when_the_connection_drops(rig: Rig) -> None:
    reader, writer = await asyncio.open_connection(
        "localhost", rig.port, ssl=ssl.create_default_context(cafile=rig.ca)
    )
    connect = b"\x00\x04MQTT\x04\x04\x00\x00\x00\x01a\x00\x11focus/desk/bridge\x00\x07offline"
    writer.write(sim_broker.encode(sim_broker.CONNECT, connect))
    await sim_broker.read_packet(reader)
    writer.close()
    await until(lambda: rig.broker.retained.get("focus/desk/bridge") == b"offline")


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
