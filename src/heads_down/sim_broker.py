"""Run the real Bridge against the display simulator until the board arrives.

ESPHome's ``host`` platform has no ``mqtt`` component, so this process is the broker the Bridge
connects to over MQTT, and it hands what the Bridge publishes to the simulator over local HTTP
(and the simulator's Commands back to the Bridge). Unlike ``sim_bridge``, nothing here decides a
Mode: the real Bridge does.

Other MQTT clients, such as a second display, can connect at the same time: messages are routed
by topic, retained messages arrive on subscribe (an empty one clears it), last wills are published
and a persistent session holds QoS 1 messages while its client is away. It is still a stand-in,
not a general broker: it accepts any user name and password, serves QoS 2 as QoS 1 and never
retransmits. It listens on the loopback interface unless ``--lan`` asks it to accept the board
from the local network, with no authentication.

Usage::

    hatch run sim-broker        # then run the Bridge with the config it prints, and `hatch run sim`
    hatch run sim-broker --lan  # also prints what the board's secrets.yaml needs
"""

import argparse
import asyncio
import secrets
import socket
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


LOCAL_NAMES = ("DNS:localhost", "IP:127.0.0.1")
"""The server certificate's names on loopback, as OpenSSL ``subjectAltName`` entries."""

ALL_INTERFACES = "0.0.0.0"  # noqa: S104 - LAN mode listens on every interface, on request
"""Where LAN mode listens for MQTT unless told otherwise."""

PROBE_ADDRESS = "10.255.255.255"
"""A private address to route towards when finding the LAN address. No packet is sent."""

BOARD_PORT = 8883
"""The port the board's ``device.yaml`` connects to."""


def subject_alt_names(lan_ip: str | None, lan_name: str | None) -> tuple[str, ...]:
    """The server certificate's names: loopback's, plus this machine's on the LAN.

    The LAN IP is named both as an IP address and as a DNS name, for TLS stacks that compare an
    IP host only against DNS names.

    Args:
        lan_ip: This machine's LAN IPv4 address, or None on loopback.
        lan_name: This machine's ``.local`` name, or None.

    Returns:
        OpenSSL ``subjectAltName`` entries such as ``DNS:localhost`` and ``IP:127.0.0.1``.
    """
    names = list(LOCAL_NAMES)
    if lan_name is not None:
        names.append(f"DNS:{lan_name}")
    if lan_ip is not None:
        names += [f"IP:{lan_ip}", f"DNS:{lan_ip}"]
    return tuple(names)


def local_name(hostname: str | None = None) -> str | None:
    """This machine's multicast DNS (``.local``) name, or None when it has no host name.

    Args:
        hostname: The host name to use; this machine's by default.
    """
    label = (socket.gethostname() if hostname is None else hostname).split(".")[0]
    return f"{label}.local" if label else None


def detect_lan_ip(probe: str = PROBE_ADDRESS) -> str | None:
    """The address this machine would send from towards ``probe``, or None without a route.

    Connecting a UDP socket only picks a route and a source address: nothing is sent.

    Args:
        probe: An address on the network whose interface to use.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        try:
            udp.connect((probe, 9))
        except OSError:
            return None
        return str(udp.getsockname()[0])


def certificate_names(cert: Path) -> set[str]:
    """The ``subjectAltName`` entries of a certificate, as ``DNS:...`` and ``IP:...``."""
    text = subprocess.run(
        ["openssl", "x509", "-in", str(cert), "-noout", "-text"],  # noqa: S607 - openssl from PATH
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    lines = text.splitlines()
    at = next(i for i, line in enumerate(lines) if "Subject Alternative Name" in line)
    entries = lines[at + 1].replace("IP Address:", "IP:").split(",")
    return {entry.strip() for entry in entries}


def ensure_certificates(
    directory: Path, names: Sequence[str] = LOCAL_NAMES
) -> tuple[Path, Path, Path]:
    """Create a throwaway CA and a server certificate for the given names, once.

    The CA is kept while its key is there, so clients that already trust it keep working. The
    server certificate is reused while it covers every name, and otherwise issued again from the
    same CA.

    Args:
        directory: Where they live. Existing files are reused.
        names: The server certificate's ``subjectAltName`` entries.

    Returns:
        The CA certificate, the server certificate and the server key.
    """
    ca, ca_key = directory / "ca.pem", directory / "ca.key"
    cert, key = directory / "server.pem", directory / "server.key"
    has_ca = ca.exists() and ca_key.exists()
    if has_ca and cert.exists() and key.exists() and set(names) <= certificate_names(cert):
        return ca, cert, key
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    config = directory / "openssl.cnf"
    # Python verifies strictly, so both certificates need their usage and key id extensions.
    config.write_text(
        "[req]\ndistinguished_name=dn\n[dn]\n"
        "[ca]\nbasicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign\n"
        "subjectKeyIdentifier=hash\n"
        "[server]\nbasicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
        f"extendedKeyUsage=serverAuth\nsubjectAltName={','.join(names)}\n"
        "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n"
    )
    new_key = ["openssl", "req", "-config", str(config), "-newkey", "rsa:2048", "-nodes"]
    request = directory / "server.csr"
    new_ca = [*new_key, "-x509", "-extensions", "ca", "-subj", "/CN=heads-down sim CA",
              "-days", "825", "-keyout", str(ca_key), "-out", str(ca)]  # fmt: skip
    commands = (
        *([] if has_ca else [new_ca]),
        [*new_key, "-subj", "/CN=localhost", "-keyout", str(key), "-out", str(request)],
        ["openssl", "x509", "-req", "-in", str(request), "-CA", str(ca), "-CAkey", str(ca_key),
         "-set_serial", str(secrets.randbits(63)), "-days", "825", "-extfile", str(config),
         "-extensions", "server", "-out", str(cert)],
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
    """Settings for one run of the fake broker.

    Attributes:
        mqtt_port: Where MQTT clients connect.
        http_port: Where the simulator connects, always on loopback.
        cert_dir: Where the CA and the server certificate live.
        lan: Whether the board on the local network should be able to connect.
        host: The address MQTT listens on, instead of loopback (or every interface in LAN mode).
        lan_ip: This machine's LAN address, instead of the one detected.
    """

    mqtt_port: int = MQTT_PORT
    http_port: int = DEFAULT_PORT
    cert_dir: Path = CERT_DIR
    lan: bool = False
    host: str | None = None
    lan_ip: str | None = None


type Runner = Callable[[Options], Awaitable[None]]


def parse_args(argv: Sequence[str]) -> Options:
    """Parse the command line. ``--lan-ip`` implies ``--lan``."""
    parser = argparse.ArgumentParser(
        prog="heads-down-sim-broker",
        description="Connect the real Bridge, and the board on the LAN, to the display simulator.",
    )
    parser.add_argument("--mqtt-port", type=int, default=MQTT_PORT, help="port for the Bridge")
    parser.add_argument("--http-port", type=int, default=DEFAULT_PORT, help="port for the sim")
    parser.add_argument("--cert-dir", type=Path, default=CERT_DIR, help="where certificates live")
    parser.add_argument(
        "--lan",
        action="store_true",
        help="accept MQTT from the local network, with no authentication (for the board)",
    )
    parser.add_argument("--host", help="address to listen on for MQTT (default: loopback)")
    parser.add_argument("--lan-ip", help="this machine's LAN address (default: detected)")
    parsed = parser.parse_args(list(argv))
    lan_ip: str | None = parsed.lan_ip
    return Options(
        int(parsed.mqtt_port),
        int(parsed.http_port),
        Path(parsed.cert_dir),
        lan=bool(parsed.lan) or lan_ip is not None,
        host=parsed.host,
        lan_ip=lan_ip,
    )


def bind_host(options: Options) -> str:
    """Where MQTT listens: the address given, else every interface in LAN mode, else loopback."""
    if options.host is not None:
        return options.host
    return ALL_INTERFACES if options.lan else DEFAULT_HOST


@dataclass(frozen=True, slots=True)
class Setup:
    """What a run of the fake broker listens on and serves.

    Attributes:
        host: The address MQTT listens on.
        ca: The CA certificate clients trust.
        cert: The server certificate.
        key: The server key.
        lan_ip: This machine's LAN address in LAN mode, else None.
        lan_name: This machine's ``.local`` name in LAN mode, if it has one.
    """

    host: str
    ca: Path
    cert: Path
    key: Path
    lan_ip: str | None = None
    lan_name: str | None = None


def prepare(
    options: Options,
    *,
    detect: Callable[[], str | None] = detect_lan_ip,
    hostname: str | None = None,
) -> Setup:
    """Choose the listening address and make sure the certificates name it.

    Args:
        options: The run's settings.
        detect: Finds this machine's LAN address, when ``--lan-ip`` doesn't give it.
        hostname: This machine's host name, for its ``.local`` name; its own by default.

    Returns:
        The listening address, the certificates and, in LAN mode, the names the board can use.

    Raises:
        SystemExit: In LAN mode, when no LAN address is given or found.
    """
    lan_ip = lan_name = None
    if options.lan:
        lan_ip = options.lan_ip or detect()
        if lan_ip is None:
            msg = "Could not find this machine's LAN address; pass it with --lan-ip ADDRESS."
            raise SystemExit(msg)
        lan_name = local_name(hostname)
    names = subject_alt_names(lan_ip, lan_name)
    ca, cert, key = ensure_certificates(options.cert_dir.expanduser(), names)
    return Setup(bind_host(options), ca, cert, key, lan_ip, lan_name)


def banner(setup: Setup, mqtt_port: int) -> str:
    """What to print once listening: the Bridge's ``[mqtt]`` table and, on the LAN, the board's.

    Args:
        setup: What the broker listens on and serves.
        mqtt_port: The MQTT port.
    """
    local = {DEFAULT_HOST, ALL_INTERFACES, "localhost"}
    bridge_host = "localhost" if setup.host in local else setup.host
    text = (
        "Fake broker ready. In the Bridge's config use:\n\n"
        f'[mqtt]\nhost = "{bridge_host}"\nport = {mqtt_port}\nusername = "bridge"\n'
        f'ca_file = "{setup.ca}"\n'
    )
    if setup.lan_ip is not None:
        pem = "".join(f"  {line}\n" for line in setup.ca.read_text().strip().splitlines())
        text += (
            "\nFor the board, in display/secrets.yaml:\n\n"
            f'mqtt_host: "{setup.lan_ip}"\nmqtt_ca: |\n{pem}'
            f"\nCA file: {setup.ca}\n"
        )
        if setup.lan_name is not None:
            text += f'The certificate also names "{setup.lan_name}".\n'
        if mqtt_port != BOARD_PORT:
            text += (
                f"Note: device.yaml connects on port {BOARD_PORT}; "
                f"this broker listens on {mqtt_port}.\n"
            )
    if setup.host not in {DEFAULT_HOST, "localhost"}:
        text += (
            f"\nWARNING: MQTT is listening on {setup.host}, port {mqtt_port}: anyone on the local "
            "network can connect, with any user name and password, and read or publish any topic. "
            "Stop it (Ctrl-C) when you are done.\n"
        )
    return text


async def run(options: Options) -> None:  # pragma: no cover - listens until interrupted
    """Listen for the Bridge, the simulator and, in LAN mode, the board."""
    setup = prepare(options)
    broker = FakeBroker()
    mqtt = await asyncio.start_server(
        broker.serve_mqtt, setup.host, options.mqtt_port, ssl=server_context(setup.cert, setup.key)
    )
    http = await serve_http(broker.handle_http, DEFAULT_HOST, options.http_port)
    print(banner(setup, options.mqtt_port), flush=True)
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
