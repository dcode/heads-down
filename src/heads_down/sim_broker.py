"""Run the real Bridge against the display simulator until the board arrives.

ESPHome's ``host`` platform has no ``mqtt`` component, so this process is the broker the Bridge
connects to over MQTT, and it hands what the Bridge publishes to the simulator over local HTTP
(and the simulator's Commands back to the Bridge). Unlike ``sim_bridge``, nothing here decides a
Mode: the real Bridge does.

It is a stand-in for one Bridge and one display, not a general broker: it accepts any user name
and password and listens on the loopback interface only.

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
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from heads_down.contract import (
    BRIDGE_TOPIC,
    COMMAND_TOPIC,
    FINISHED_TOPIC,
    HEARTBEAT_S,
    STATE_TOPIC,
    ContractError,
    parse_command,
    parse_finished,
)
from heads_down.sim_bridge import DEFAULT_HOST, DEFAULT_PORT, serve_http

MQTT_PORT = 8883
CERT_DIR = Path("~/.config/heads-down/sim")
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


@dataclass
class FakeBroker:
    """One Bridge on MQTT on one side, the simulator's HTTP requests on the other.

    Attributes:
        clock: Where the time comes from.
        retained: The last payload the Bridge published on each retained topic.
    """

    clock: Callable[[], datetime] = _clock
    retained: dict[str, bytes] = field(default_factory=dict)
    _heard: datetime | None = field(default=None, init=False)
    _writer: asyncio.StreamWriter | None = field(default=None, init=False)
    _backlog: list[tuple[str, bytes]] = field(default_factory=list, init=False)
    _packet_id: int = field(default=0, init=False)

    async def serve_mqtt(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """Serve the Bridge's connection until it ends, publishing its last will if it drops."""
        will: tuple[str, bytes] | None = None
        try:
            kind, _, body = await read_packet(reader)
            if kind != CONNECT:
                return
            will, keepalive = self._read_connect(body)
            writer.write(encode(CONNACK, b"\x00\x00"))
            while True:
                async with asyncio.timeout(keepalive * 1.5 or None):
                    kind, flags, body = await read_packet(reader)
                if kind == DISCONNECT:
                    will = None
                    return
                self._handle(writer, kind, flags, body)
                await writer.drain()
        except asyncio.IncompleteReadError, ConnectionError, TimeoutError:
            pass
        finally:
            if self._writer is writer:
                self._writer = None
            if will is not None:
                self._store(*will)
            writer.close()

    @staticmethod
    def _read_connect(body: bytes) -> tuple[tuple[str, bytes] | None, int]:
        _, at = _field(body, 0)  # protocol name
        flags, keepalive = body[at + 1], int.from_bytes(body[at + 2 : at + 4])
        _, at = _field(body, at + 4)  # client id
        if not flags & 0x04:
            return None, keepalive
        topic, at = _field(body, at)
        payload, _ = _field(body, at)
        return (topic.decode(), payload), keepalive

    def _handle(self, writer: asyncio.StreamWriter, kind: int, flags: int, body: bytes) -> None:
        if kind == PUBLISH:
            topic, at = _field(body, 0)
            if flags & 0x06:  # QoS 1: acknowledge the packet id
                writer.write(encode(PUBACK, body[at : at + 2]))
                at += 2
            self._heard = self.clock()
            self._store(topic.decode(), body[at:])
        elif kind == SUBSCRIBE:
            at, granted = 2, bytearray()
            while at < len(body):
                _, at = _field(body, at)
                granted.append(min(body[at], 1))
                at += 1
            writer.write(encode(SUBACK, body[:2] + bytes(granted)))
            # The Bridge subscribes to Commands and Finished messages, so it can now be sent them.
            self._writer = writer
            backlog, self._backlog = self._backlog, []
            for message in backlog:
                self.publish(*message)
        elif kind == PINGREQ:
            writer.write(encode(PINGRESP))

    def _store(self, topic: str, payload: bytes) -> None:
        if topic in {STATE_TOPIC.name, BRIDGE_TOPIC.name}:
            self.retained[topic] = payload

    def publish(self, topic: str, payload: bytes) -> None:
        """Send a QoS 1 message to the Bridge, or hold it until the Bridge is back."""
        if self._writer is None:
            self._backlog.append((topic, payload))
            return
        self._packet_id = self._packet_id % 0xFFFF + 1
        body = _string(topic) + self._packet_id.to_bytes(2) + payload
        self._writer.write(encode(PUBLISH, body, flags=0x02))

    def handle_http(self, method: str, path: str, body: bytes) -> tuple[int, str]:
        """Answer the simulator the way ``sim_bridge`` does, from what the Bridge published."""
        match method, path:
            case "GET", "/state":
                if self.retained.get(BRIDGE_TOPIC.name) != b"online":
                    return 503, "offline"
                state = self.retained.get(STATE_TOPIC.name)
                if (
                    state is None
                    or self._heard is None
                    or self.clock() - self._heard > SILENT_AFTER
                ):
                    return 204, ""
                return 200, state.decode()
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
