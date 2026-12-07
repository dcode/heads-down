"""Run the real Bridge against the display simulator until the board arrives.

ESPHome's ``host`` platform has no ``mqtt`` component, so this process is the broker the Bridge
connects to over MQTT, and it hands what the Bridge publishes to the simulator over local HTTP
(and the simulator's Commands back to the Bridge). Unlike ``sim_bridge``, nothing here decides a
Mode: the real Bridge does.

Other MQTT clients, such as a second display, can connect at the same time: messages are routed
by topic, retained messages arrive on subscribe (an empty one clears it), last wills are published
and a persistent session holds QoS 1 messages while its client is away. It is still a stand-in,
not a general broker: it accepts any user name and password, serves QoS 2 as QoS 1, never
retransmits and listens on the loopback interface only.

Usage::

    hatch run sim-broker     # then run the Bridge with the config it prints, and `hatch run sim`
"""

import argparse
import asyncio
import ssl
import subprocess
import sys
from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from heads_down.contract import (
    BRIDGE_TOPIC,
    COMMAND_TOPIC,
    FINISHED_TOPIC,
    HEARTBEAT_S,
    HEARTBEAT_TOPIC,
    STATE_TOPIC,
    ContractError,
    parse_command,
    parse_finished,
)
from heads_down.sim_bridge import CERT_DIR, DEFAULT_HOST, DEFAULT_PORT, MQTT_PORT, serve_http

SILENT_AFTER = timedelta(seconds=HEARTBEAT_S * 1.5)
"""No message from the Bridge for this long means the display should hear nothing."""

# MQTT 3.1.1 control packet types (the high four bits of the first byte).
CONNECT, CONNACK, PUBLISH, PUBACK = 1, 2, 3, 4
SUBSCRIBE, SUBACK, PINGREQ, PINGRESP, DISCONNECT = 8, 9, 12, 13, 14


def encode(kind: int, body: bytes = b"", flags: int = 0) -> bytes:
    """Build one MQTT packet."""
    length, remaining = bytearray(), len(body)
    while True:
        remaining, digit = divmod(remaining, 128)
        length.append(digit | (0x80 if remaining else 0))
        if not remaining:
            return bytes([kind << 4 | flags]) + bytes(length) + body


async def read_packet(reader: asyncio.StreamReader) -> tuple[int, int, bytes]:
    """Read one packet as ``(type, flags, body)``."""
    first = (await reader.readexactly(1))[0]
    length, shift = 0, 0
    while True:
        digit = (await reader.readexactly(1))[0]
        length |= (digit & 0x7F) << shift
        shift += 7
        if not digit & 0x80:
            return first >> 4, first & 0x0F, await reader.readexactly(length)


def _field(body: bytes, at: int) -> tuple[bytes, int]:
    """Read a length-prefixed field and return it with the offset after it."""
    end = at + 2 + int.from_bytes(body[at : at + 2])
    return body[at + 2 : end], end


def _string(value: str) -> bytes:
    data = value.encode()
    return len(data).to_bytes(2) + data


def _clock() -> datetime:
    return datetime.now(UTC)


def matches(topic_filter: str, topic: str) -> bool:
    """Say whether a topic filter, with ``+`` and ``#`` wildcards, matches a topic."""
    filters, levels = topic_filter.split("/"), topic.split("/")
    for at, level in enumerate(filters):
        if level == "#":
            return True
        if at >= len(levels) or level not in {"+", levels[at]}:
            return False
    return len(filters) == len(levels)


def granted_qos(subscriptions: dict[str, int], topic: str) -> int | None:
    """The highest QoS among the subscriptions whose filter matches the topic, or None."""
    levels = [qos for topic_filter, qos in subscriptions.items() if matches(topic_filter, topic)]
    return max(levels) if levels else None


@dataclass(frozen=True, slots=True)
class Message:
    """A message as the broker routes it.

    Attributes:
        topic: Where it is published.
        payload: Its bytes.
        qos: Its delivery level, 0 or 1.
        retain: Whether the broker keeps it for later subscribers.
    """

    topic: str
    payload: bytes
    qos: int
    retain: bool = False


@dataclass(frozen=True, slots=True)
class Retained:
    """What the broker keeps for one topic: the last retained payload and its QoS."""

    payload: bytes
    qos: int


@dataclass(frozen=True, slots=True)
class _Connect:
    client_id: str
    clean: bool
    keepalive: int
    will: Message | None


@dataclass
class _Session:
    """What the broker keeps for one client id: its subscriptions and, while away, its messages."""

    subscriptions: dict[str, int] = field(default_factory=dict)
    writer: asyncio.StreamWriter | None = None
    backlog: list[tuple[str, bytes]] = field(default_factory=list)
    packet_id: int = 0

    def granted(self, topic: str) -> int | None:
        """The highest QoS this session subscribed to the topic at, or None."""
        return granted_qos(self.subscriptions, topic)

    def send(self, topic: str, payload: bytes, qos: int, *, retain: bool = False) -> None:
        """Write a message to the client, or hold it while the client is away if it is QoS 1."""
        if self.writer is None:
            if qos:
                self.backlog.append((topic, payload))
            return
        body = _string(topic)
        if qos:
            self.packet_id = self.packet_id % 0xFFFF + 1
            body += self.packet_id.to_bytes(2)
        self.writer.write(encode(PUBLISH, body + payload, flags=qos << 1 | retain))


@dataclass
class FakeBroker:
    """A small MQTT broker for a Bridge and its displays, plus the simulator's HTTP requests.

    Messages are routed by topic, with ``+`` and ``#`` wildcards. Retained messages are delivered
    on subscribe, and an empty retained message clears the topic's. Last wills are published when
    a client drops, and a client that connects with clean session off keeps its subscriptions and
    QoS 1 messages while it is away. QoS 2 is served as QoS 1 and nothing is retransmitted.

    Attributes:
        clock: Where the time comes from.
        retained: The last retained payload and its QoS on each topic.
    """

    clock: Callable[[], datetime] = _clock
    retained: dict[str, Retained] = field(default_factory=dict)
    _heard: datetime | None = field(default=None, init=False)
    _sessions: dict[str, _Session] = field(default_factory=dict, init=False)
    _held: list[tuple[str, bytes]] = field(default_factory=list, init=False)

    async def serve_mqtt(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """Serve one client's connection until it ends, publishing its last will if it drops."""
        connect: _Connect | None = None
        session: _Session | None = None
        try:
            kind, _, body = await read_packet(reader)
            if kind != CONNECT:
                return
            connect = self._read_connect(body)
            session, present = self._attach(connect, writer)
            writer.write(encode(CONNACK, bytes([present, 0])))
            backlog, session.backlog = session.backlog, []
            for topic, payload in backlog:
                session.send(topic, payload, 1)
            while True:
                async with asyncio.timeout(connect.keepalive * 1.5 or None):
                    kind, flags, body = await read_packet(reader)
                if kind == DISCONNECT:
                    connect = replace(connect, will=None)
                    return
                self._handle(session, writer, kind, flags, body)
                await writer.drain()
        except asyncio.IncompleteReadError, ConnectionError, TimeoutError:
            pass
        finally:
            if connect is not None and session is not None:
                self._detach(connect, session, writer)
            writer.close()

    def _attach(self, connect: _Connect, writer: asyncio.StreamWriter) -> tuple[_Session, bool]:
        old = self._sessions.pop(connect.client_id, None)
        if old is not None:
            old.writer = None  # the new connection takes the session over
        present = old is not None and not connect.clean
        session = old if old is not None and present else _Session()
        session.writer = writer
        self._sessions[connect.client_id] = session
        return session, present

    def _detach(self, connect: _Connect, session: _Session, writer: asyncio.StreamWriter) -> None:
        if session.writer is writer:
            session.writer = None
            if connect.clean:
                del self._sessions[connect.client_id]
        if connect.will is not None:
            self._route(connect.will)

    @staticmethod
    def _read_connect(body: bytes) -> _Connect:
        _, at = _field(body, 0)  # protocol name
        flags, keepalive = body[at + 1], int.from_bytes(body[at + 2 : at + 4])
        client_id, at = _field(body, at + 4)
        will = None
        if flags & 0x04:
            topic, at = _field(body, at)
            payload, _ = _field(body, at)
            will = Message(topic.decode(), payload, min(flags >> 3 & 0x03, 1), bool(flags & 0x20))
        return _Connect(client_id.decode(), bool(flags & 0x02), keepalive, will)

    def _handle(
        self, session: _Session, writer: asyncio.StreamWriter, kind: int, flags: int, body: bytes
    ) -> None:
        if kind == PUBLISH:
            topic, at = _field(body, 0)
            qos = min(flags >> 1 & 0x03, 1)
            if qos:  # acknowledge the packet id
                writer.write(encode(PUBACK, body[at : at + 2]))
                at += 2
            self._route(Message(topic.decode(), body[at:], qos, bool(flags & 0x01)))
        elif kind == SUBSCRIBE:
            at, granted, added = 2, bytearray(), dict[str, int]()
            while at < len(body):
                topic_filter, at = _field(body, at)
                added[topic_filter.decode()] = min(body[at], 1)
                granted.append(min(body[at], 1))
                at += 1
            session.subscriptions.update(added)
            writer.write(encode(SUBACK, body[:2] + bytes(granted)))
            for topic, kept in self.retained.items():
                level = granted_qos(added, topic)
                if level is not None:
                    session.send(topic, kept.payload, min(kept.qos, level), retain=True)
            held, self._held = self._held, []
            for message in held:
                self.publish(*message)
        elif kind == PINGREQ:
            writer.write(encode(PINGRESP))

    def _route(self, message: Message) -> bool:
        """Deliver a message to every matching session. Returns whether any session matched."""
        topic, payload = message.topic, message.payload
        if topic in {STATE_TOPIC.name, HEARTBEAT_TOPIC.name}:
            self._heard = self.clock()
        if message.retain and payload:
            self.retained[topic] = Retained(payload, message.qos)
        elif message.retain:  # an empty retained message clears the topic's retained one
            self.retained.pop(topic, None)
        delivered = False
        for session in self._sessions.values():
            granted = session.granted(topic)
            if granted is not None:
                session.send(topic, payload, min(message.qos, granted))
                delivered = True
        return delivered

    def publish(self, topic: str, payload: bytes) -> None:
        """Publish a QoS 1 message for the simulator, holding it until something subscribes."""
        if not self._route(Message(topic, payload, 1)):
            self._held.append((topic, payload))

    def handle_http(self, method: str, path: str, body: bytes) -> tuple[int, str]:
        """Answer the simulator the way ``sim_bridge`` does, from what the Bridge published."""
        match method, path:
            case "GET", "/state":
                status = self.retained.get(BRIDGE_TOPIC.name)
                if status is None or status.payload != b"online":
                    return 503, "offline"
                state = self.retained.get(STATE_TOPIC.name)
                if (
                    state is None
                    or self._heard is None
                    or self.clock() - self._heard > SILENT_AFTER
                ):
                    return 204, ""
                return 200, state.payload.decode()
            case "POST", "/command" | "/finished":
                parse, rule = (
                    (parse_command, COMMAND_TOPIC)
                    if path == "/command"
                    else (parse_finished, FINISHED_TOPIC)
                )
                try:
                    parse(body)
                except ContractError as error:
                    return 400, str(error)
                self.publish(rule.name, body)
                return 202, ""
            case _:
                return 404, ""


def ensure_certificates(directory: Path) -> tuple[Path, Path, Path]:
    """Create a throwaway CA and a localhost server certificate, once.

    Args:
        directory: Where they live. Existing files are reused.

    Returns:
        The CA certificate, the server certificate and the server key.
    """
    ca, ca_key = directory / "ca.pem", directory / "ca.key"
    cert, key = directory / "server.pem", directory / "server.key"
    if ca.exists() and cert.exists() and key.exists():
        return ca, cert, key
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    config = directory / "openssl.cnf"
    # Python verifies strictly, so both certificates need their usage and key id extensions.
    config.write_text(
        "[req]\ndistinguished_name=dn\n[dn]\n"
        "[ca]\nbasicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign\n"
        "subjectKeyIdentifier=hash\n"
        "[server]\nbasicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\nsubjectAltName=DNS:localhost,IP:127.0.0.1\n"
        "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n"
    )
    new_key = ["openssl", "req", "-config", str(config), "-newkey", "rsa:2048", "-nodes"]
    request = directory / "server.csr"
    commands = (
        [*new_key, "-x509", "-extensions", "ca", "-subj", "/CN=heads-down sim CA",
         "-days", "825", "-keyout", str(ca_key), "-out", str(ca)],
        [*new_key, "-subj", "/CN=localhost", "-keyout", str(key), "-out", str(request)],
        ["openssl", "x509", "-req", "-in", str(request), "-CA", str(ca), "-CAkey", str(ca_key),
         "-set_serial", "1", "-days", "825", "-extfile", str(config), "-extensions", "server",
         "-out", str(cert)],
    )  # fmt: skip
    for command in commands:
        subprocess.run(command, check=True, capture_output=True)
    return ca, cert, key


def server_context(cert: Path, key: Path) -> ssl.SSLContext:
    """Build the broker's TLS context."""
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.load_cert_chain(cert, key)
    return context


@dataclass(frozen=True, slots=True)
class Options:
    """Settings for one run of the fake broker."""

    mqtt_port: int = MQTT_PORT
    http_port: int = DEFAULT_PORT
    cert_dir: Path = CERT_DIR


type Runner = Callable[[Options], Awaitable[None]]


def parse_args(argv: Sequence[str]) -> Options:
    """Parse the command line."""
    parser = argparse.ArgumentParser(
        prog="heads-down-sim-broker",
        description="Connect the real Bridge to the display simulator.",
    )
    parser.add_argument("--mqtt-port", type=int, default=MQTT_PORT, help="port for the Bridge")
    parser.add_argument("--http-port", type=int, default=DEFAULT_PORT, help="port for the sim")
    parser.add_argument("--cert-dir", type=Path, default=CERT_DIR, help="where certificates live")
    parsed = parser.parse_args(list(argv))
    return Options(int(parsed.mqtt_port), int(parsed.http_port), Path(parsed.cert_dir))


async def run(options: Options) -> None:  # pragma: no cover - listens until interrupted
    """Listen for the Bridge and the simulator."""
    ca, cert, key = ensure_certificates(options.cert_dir.expanduser())
    broker = FakeBroker()
    mqtt = await asyncio.start_server(
        broker.serve_mqtt, DEFAULT_HOST, options.mqtt_port, ssl=server_context(cert, key)
    )
    http = await serve_http(broker.handle_http, DEFAULT_HOST, options.http_port)
    print(
        "Fake broker ready. In the Bridge's config use:\n\n"
        f'[mqtt]\nhost = "localhost"\nport = {options.mqtt_port}\nusername = "bridge"\n'
        f'ca_file = "{ca}"\n',
        flush=True,
    )
    async with mqtt, http:
        await asyncio.gather(mqtt.serve_forever(), http.serve_forever())


def main(argv: Sequence[str] | None = None, *, runner: Runner = run) -> int:
    """Entry point for the fake broker. Returns the process exit code."""
    options = parse_args(sys.argv[1:] if argv is None else argv)
    with suppress(KeyboardInterrupt):
        asyncio.run(runner(options))
    return 0


if __name__ == "__main__":  # pragma: no cover - module entry point
    sys.exit(main())
