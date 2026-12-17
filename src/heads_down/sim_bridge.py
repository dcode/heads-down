"""A fake Bridge that drives a display, for developing the UI without a real Bridge or vault.

ESPHome's ``host`` platform has no ``mqtt`` component (see DESIGN.md), so by default the simulator
talks to this process over plain HTTP on the loopback interface instead of MQTT. The messages are
still the contract's: ``GET /state`` returns a State (see ``docs/CONTRACT.md``) and
``POST /command`` takes a Command.

With ``--mqtt`` it is an MQTT client instead, like the real Bridge: it connects to a broker (by
default the fake broker, ``hatch run sim-broker``), publishes the retained status and State and the
heartbeat, and takes Commands and Finished messages. Any MQTT display can use it, and the
simulator still reads the same State over the fake broker's HTTP side.

Usage::

    hatch run sim-bridge                  # serve on 127.0.0.1:8766, start idle
    hatch run sim-bridge --mode focus     # start in another Mode
    hatch run sim-bridge --mqtt           # publish on the fake broker instead

While it runs, type ``mode focus`` (or any Mode name) to force a Mode, and ``link offline`` or
``link silent`` to make the display see a Link loss (``link live`` restores it).
Commands from a display move the fake Bridge through the Modes the way the real one does.
"""

import argparse
import asyncio
import sys
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Protocol

from heads_down.bridge import OFFLINE_WILL, Clock, MqttClient, SystemClock
from heads_down.config import MqttConfig
from heads_down.contract import (
    BRIDGE_OFFLINE,
    BRIDGE_ONLINE,
    BRIDGE_TOPIC,
    COMMAND_TOPIC,
    FINISHED_TOPIC,
    HEARTBEAT_S,
    HEARTBEAT_TOPIC,
    KEEPALIVE_S,
    STATE_TOPIC,
    AgendaItem,
    AgendaKind,
    Command,
    CommandName,
    ContractError,
    Finished,
    MeetingRef,
    Mode,
    State,
    TaskRef,
    Timer,
    TimerKind,
    TimerStatus,
    parse_command,
    parse_finished,
)
from heads_down.mqtt import build_client

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8766
"""Not 8765: the real Bridge listens there for TaskNotes webhooks."""
MQTT_PORT = 8883
CERT_DIR = Path("~/.config/heads-down/sim")
"""Where the fake broker keeps its throwaway CA and server certificate."""
BROKER_HOST = "localhost"
"""The fake broker's certificate names ``localhost``."""
CLIENT_ID = "heads-down-sim-bridge"
POMODORO_S = 1500
BREAK_S = 300
MEETING_LEAD_S = 300
MEETING_LENGTH_S = 1800
EXIT_INTERRUPTED = 130
TICK_S = 1
"""How often the fake Bridge on MQTT checks for a changed State or outage."""
CONSOLE_WORDS = 2
"""Words in a console command such as ``mode focus``."""
REQUEST_LINE_WORDS = 2
"""Words in an HTTP request line that matter here: the method and the path."""

SAMPLE_TASKS = (
    TaskRef("TaskNotes/Tasks/config-loader.md", "Write the bridge's config loader"),
    TaskRef("TaskNotes/Tasks/tls-review.md", "Review PR: TLS context for MQTT client"),
    TaskRef("TaskNotes/Tasks/estimates.md", "Update sprint ticket estimates"),
    TaskRef("TaskNotes/Tasks/mosquitto-cert.md", "Issue Mosquitto cert from internal CA"),
    TaskRef("TaskNotes/Tasks/design-comments.md", "Reply to design review comments"),
)
SAMPLE_AGENDA = (
    AgendaItem(AgendaKind.MEETING, "Sprint planning", "10:30", "11:00"),
    AgendaItem(AgendaKind.TIME_BLOCK, "Deep work: focus bridge", "11:00", "12:30"),
    AgendaItem(AgendaKind.TIME_BLOCK, "Lunch", "12:30", "13:00"),
    AgendaItem(AgendaKind.MEETING, "Design review", "13:00", "13:30"),
    AgendaItem(AgendaKind.TIME_BLOCK, "PR reviews", "13:30", "14:00"),
)

_LOCAL_MINUTE = "%Y-%m-%dT%H:%M"
_REASONS = {
    200: "OK",
    202: "Accepted",
    400: "Bad Request",
    204: "No Content",
    404: "Not Found",
    405: "Method Not Allowed",
    503: "Service Unavailable",
}


class Outage(StrEnum):
    """What the display's transport sees of the fake Bridge.

    ``GET /state`` stands in for the board's MQTT subscriptions, so each value maps to one way the
    Link goes wrong: ``live`` is a normal answer, ``offline`` is the retained status topic saying
    ``offline`` (503), and ``silent`` is no State or heartbeat arriving (204), which the display
    turns into ``stale`` once its timeout runs out. A refused connection is the display's own
    broker loss and needs no value here: stop the process.
    """

    LIVE = "live"
    OFFLINE = "offline"
    SILENT = "silent"


@dataclass  # mutable on purpose: the console and the Commands change it as the simulator runs
class FakeBridge:
    """The smallest Bridge that can move the display through every Mode.

    Attributes:
        received: Every valid Command that arrived, whether or not it changed anything.
        finished: Every valid Finished message that arrived. It is kept even during an outage,
            as the broker's persistent session would hold it for the Bridge.
        outage: How the Bridge currently looks to the display. The Bridge itself keeps running.
    """

    received: list[Command] = field(default_factory=list)
    finished: list[Finished] = field(default_factory=list)
    outage: Outage = Outage.LIVE
    _mode: Mode = field(default=Mode.IDLE, init=False, repr=False)
    _timer: Timer | None = field(default=None, init=False, repr=False)
    _task: TaskRef | None = field(default=None, init=False, repr=False)
    _meeting: MeetingRef | None = field(default=None, init=False, repr=False)
    _stamp: datetime | None = field(default=None, init=False, repr=False)

    def state(self, now: datetime) -> State:
        """Return the State at ``now``, letting a Pomodoro and then its Break run out."""
        self._expire(now)
        if self._stamp is None:
            self._stamp = now
        return State(
            mode=self._mode,
            sent_at=self._stamp,
            timer=self._timer,
            task=self._task,
            meeting=self._meeting,
            agenda=SAMPLE_AGENDA if self._mode is Mode.IDLE else (),
            tasks=SAMPLE_TASKS if self._mode is Mode.IDLE else (),
            skip_break_allowed=self._mode is Mode.BREAK,
        )

    def set_mode(self, mode: Mode, now: datetime) -> None:
        """Force a Mode with plausible sample data."""
        self._stamp = now
        self._mode = mode
        self._timer = None
        self._task = None
        self._meeting = None
        if mode in {Mode.FOCUS, Mode.MEETING_SOON}:
            self._task = SAMPLE_TASKS[0]
            self._timer = self._pomodoro(now, POMODORO_S)
        if mode is Mode.BREAK:
            self._timer = self._break(now + timedelta(seconds=BREAK_S))
        if mode in {Mode.MEETING_SOON, Mode.AFTER_MEETING}:
            self._meeting = self._sample_meeting(now, soon=mode is Mode.MEETING_SOON)
        if mode is Mode.AFTER_MEETING:
            self._task = SAMPLE_TASKS[0]

    def apply(self, command: Command, now: datetime) -> bool:
        """Apply a Command if it fits the current Mode, as the real Bridge does.

        Returns:
            Whether the Command changed anything.
        """
        self.received.append(command)
        self._expire(now)
        timer = self._timer
        match command.command:
            case CommandName.START_POMODORO if self._mode in {Mode.IDLE, Mode.AFTER_MEETING}:
                self._start(command.task_id or "", now)
            case CommandName.PAUSE if self._running_pomodoro():
                assert timer is not None  # noqa: S101 - narrowed by _running_pomodoro
                assert timer.ends_at is not None  # noqa: S101 - narrowed above
                left = max(0, round((timer.ends_at - now).total_seconds()))
                self._timer = replace(
                    timer, status=TimerStatus.PAUSED, ends_at=None, remaining_s=left
                )
            case CommandName.RESUME if self._paused_pomodoro():
                assert timer is not None  # noqa: S101 - narrowed by _paused_pomodoro
                assert timer.remaining_s is not None  # noqa: S101 - narrowed above
                self._timer = replace(
                    timer,
                    status=TimerStatus.RUNNING,
                    ends_at=now + timedelta(seconds=timer.remaining_s),
                    remaining_s=None,
                )
            case CommandName.STOP_POMODORO if self._mode is Mode.FOCUS:
                self.set_mode(Mode.IDLE, now)
            case CommandName.SKIP_BREAK if self._mode is Mode.BREAK:
                self.set_mode(Mode.IDLE, now)
            case CommandName.DISMISS if self._mode is Mode.AFTER_MEETING:
                self.set_mode(Mode.IDLE, now)
            case CommandName.NOT_NOW if self._mode is Mode.MEETING_SOON:
                self._mode = Mode.FOCUS if timer is not None else Mode.IDLE
                self._meeting = None
            case _:
                return False
        self._stamp = now
        return True

    def _running_pomodoro(self) -> bool:
        return (
            self._mode in {Mode.FOCUS, Mode.MEETING_SOON}
            and self._timer is not None
            and self._timer.status is TimerStatus.RUNNING
        )

    def _paused_pomodoro(self) -> bool:
        return (
            self._mode is Mode.FOCUS
            and self._timer is not None
            and self._timer.status is TimerStatus.PAUSED
        )

    def _start(self, task_id: str, now: datetime) -> None:
        known = {task.id: task for task in SAMPLE_TASKS}
        self._task = known.get(task_id) or TaskRef(task_id, PurePosixPath(task_id).stem)
        self._mode = Mode.FOCUS
        self._meeting = None
        self._timer = self._pomodoro(now, POMODORO_S)

    @staticmethod
    def _pomodoro(now: datetime, seconds: int) -> Timer:
        return Timer(
            TimerKind.POMODORO,
            TimerStatus.RUNNING,
            POMODORO_S,
            ends_at=now + timedelta(seconds=seconds),
        )

    @staticmethod
    def _break(ends_at: datetime) -> Timer:
        return Timer(TimerKind.BREAK, TimerStatus.RUNNING, BREAK_S, ends_at=ends_at)

    @staticmethod
    def _sample_meeting(now: datetime, *, soon: bool) -> MeetingRef:
        local = now.astimezone()
        start = local + timedelta(seconds=MEETING_LEAD_S) if soon else local - timedelta(minutes=30)
        end = start + timedelta(seconds=MEETING_LENGTH_S)
        return MeetingRef(
            "Sprint planning", start.strftime(_LOCAL_MINUTE), end.strftime(_LOCAL_MINUTE)
        )

    def _expire(self, now: datetime) -> None:
        while (
            self._mode in {Mode.FOCUS, Mode.BREAK}
            and self._timer is not None
            and self._timer.ends_at is not None
            and self._timer.ends_at <= now
        ):
            self._stamp = self._timer.ends_at
            if self._mode is Mode.FOCUS:
                self._mode = Mode.BREAK
                self._task = None
                self._timer = self._break(self._timer.ends_at + timedelta(seconds=BREAK_S))
            else:
                self._mode = Mode.IDLE
                self._timer = None


def console_line(bridge: FakeBridge, line: str, now: datetime) -> str:
    """Handle one line typed at the console and return what to print."""
    words = line.split()
    if not words:
        return ""
    if len(words) == CONSOLE_WORDS and words[0] == "mode":
        try:
            mode = Mode(words[1])
        except ValueError:
            return f"unknown mode {words[1]!r}; use one of {', '.join(m.value for m in Mode)}"
        bridge.set_mode(mode, now)
        return f"now in {mode.value}"
    if len(words) == CONSOLE_WORDS and words[0] == "link":
        try:
            bridge.outage = Outage(words[1])
        except ValueError:
            return f"unknown link {words[1]!r}; use one of {', '.join(o.value for o in Outage)}"
        return f"link is now {bridge.outage.value}"
    return (
        "Type 'mode <name>' to force a Mode, for example 'mode meeting-soon', "
        "or 'link live|offline|silent' to simulate a Link loss."
    )


class _OverMqtt:
    """Publishes a fake Bridge's State and Link signals on MQTT and feeds it what displays send."""

    def __init__(
        self, bridge: FakeBridge, client: MqttClient, clock: Clock, report: Callable[[str], None]
    ) -> None:
        self.bridge = bridge
        self.client = client
        self.clock = clock
        self.report = report
        self._offline: bool | None = None
        self._sent: str | None = None
        self._beat: datetime | None = None

    async def sync(self, *, republish: bool = False) -> None:
        """Bring the broker up to date with the fake Bridge and its outage.

        Args:
            republish: Publish the State even if it has not changed, as the real Bridge does after
                every Command.
        """
        offline = self.bridge.outage is Outage.OFFLINE
        if offline != self._offline:
            status = BRIDGE_OFFLINE if offline else BRIDGE_ONLINE
            await self.client.publish(
                BRIDGE_TOPIC.name, status, BRIDGE_TOPIC.qos, retain=BRIDGE_TOPIC.retain
            )
            self._offline = offline
        if self.bridge.outage is not Outage.LIVE:
            self._beat = None  # back on the air: State and a heartbeat at once
            return
        now = self.clock.now()
        beat = self._beat is None or (now - self._beat).total_seconds() >= HEARTBEAT_S
        state = self.bridge.state(now).to_json()
        if beat or republish or state != self._sent:
            await self.client.publish(
                STATE_TOPIC.name, state, STATE_TOPIC.qos, retain=STATE_TOPIC.retain
            )
            self._sent = state
        if beat:
            await self.client.publish(
                HEARTBEAT_TOPIC.name, now.isoformat(), HEARTBEAT_TOPIC.qos, retain=False
            )
            self._beat = now

    async def tick(self) -> None:
        """Sync once a second, so console changes and expiring countdowns go out promptly."""
        while True:
            await self.sync()
            await self.clock.sleep(TICK_S)

    async def receive(self) -> None:
        """Apply each Command and keep each Finished message, as ``POST`` does over HTTP."""
        async for message in self.client.messages():
            try:
                if message.topic == COMMAND_TOPIC.name:
                    command = parse_command(message.payload)
                    self.bridge.apply(command, self.clock.now())
                    self.report(f"received {command.to_json()}")
                    await self.sync(republish=True)
                else:
                    record = parse_finished(message.payload)
                    self.bridge.finished.append(record)
                    self.report(f"finished {record.to_json()}")
            except ContractError as error:
                self.report(f"ignored a message on {message.topic}: {error}")


async def run_over_mqtt(
    bridge: FakeBridge, client: MqttClient, clock: Clock, report: Callable[[str], None] = print
) -> None:
    """Drive displays over MQTT the way the real Bridge does, until cancelled.

    The fake Bridge announces ``online`` (retained), publishes its State (retained) whenever it
    changes and with every heartbeat, and takes Commands and Finished messages. Its ``outage``
    works as on HTTP: ``offline`` publishes the retained ``offline`` status, ``silent`` stops the
    State and heartbeats, and ``live`` brings both back.

    Args:
        bridge: The fake Bridge to publish and to feed.
        client: An unconnected client whose last will is the retained ``offline`` status.
        clock: The time source.
        report: Where to say what arrived.
    """
    over = _OverMqtt(bridge, client, clock, report)
    await client.connect()
    try:
        await client.subscribe(COMMAND_TOPIC.name, COMMAND_TOPIC.qos)
        await client.subscribe(FINISHED_TOPIC.name, FINISHED_TOPIC.qos)
        async with asyncio.TaskGroup() as group:
            group.create_task(over.tick())
            group.create_task(over.receive())
    finally:
        await client.publish(
            BRIDGE_TOPIC.name, BRIDGE_OFFLINE, BRIDGE_TOPIC.qos, retain=BRIDGE_TOPIC.retain
        )
        await client.disconnect()


def _get_state(bridge: FakeBridge, now: datetime) -> tuple[int, str]:
    if bridge.outage is Outage.OFFLINE:
        return 503, "offline"
    if bridge.outage is Outage.SILENT:
        return 204, ""
    return 200, bridge.state(now).to_json()


def handle(
    bridge: FakeBridge, method: str, path: str, body: bytes, now: datetime
) -> tuple[int, str]:
    """Answer one request.

    ``GET /state`` reads the State (or reports an outage), ``POST /command`` sends a Command and
    ``POST /finished`` sends a Finished message.
    """
    route = (method, path)
    if route == ("GET", "/state"):
        return _get_state(bridge, now)
    if route in {("POST", "/command"), ("POST", "/finished")}:
        try:
            if path == "/command":
                bridge.apply(parse_command(body), now)
            else:
                bridge.finished.append(parse_finished(body))
        except ContractError as error:
            return 400, str(error)
        return 202, ""
    return (405 if path in {"/state", "/command", "/finished"} else 404), ""


class _Writer(Protocol):
    def write(self, data: bytes) -> None: ...
    async def drain(self) -> None: ...
    def close(self) -> None: ...
    async def wait_closed(self) -> None: ...


async def _read_request(reader: asyncio.StreamReader) -> tuple[str, str, bytes] | None:
    parts = (await reader.readline()).decode("latin-1").split()
    if len(parts) < REQUEST_LINE_WORDS:
        return None
    length = 0
    while line := (await reader.readline()).strip():
        name, _, value = line.decode("latin-1").partition(":")
        if name.lower() == "content-length":
            try:
                length = int(value)
            except ValueError:
                return None
    body = await reader.readexactly(length) if length else b""
    return parts[0], parts[1], body


type Handler = Callable[[str, str, bytes], tuple[int, str]]
"""Answers one request's method, path and body with a status and a response body."""


async def serve_connection(
    bridge: FakeBridge,
    clock: Callable[[], datetime],
    reader: asyncio.StreamReader,
    writer: _Writer,
) -> None:
    """Serve one HTTP request for the fake Bridge on a connection, then close it."""
    await serve_request(lambda *request: handle(bridge, *request, clock()), reader, writer)


async def serve_http(handler: Handler, host: str, port: int) -> asyncio.Server:
    """Listen for the simulator's requests and answer them with ``handler``."""

    async def on_connect(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await serve_request(handler, reader, writer)

    return await asyncio.start_server(on_connect, host, port)


async def serve_request(handler: Handler, reader: asyncio.StreamReader, writer: _Writer) -> None:
    """Serve one HTTP request on a connection, then close it."""
    request = await _read_request(reader)
    status, body = 400, "bad request"
    if request is not None:
        status, body = handler(*request)
    payload = body.encode()
    head = (
        f"HTTP/1.1 {status} {_REASONS[status]}\r\n"
        "Content-Type: application/json\r\n"
        f"Content-Length: {len(payload)}\r\n"
        "Connection: close\r\n\r\n"
    )
    writer.write(head.encode() + payload)
    await writer.drain()
    writer.close()
    await writer.wait_closed()


@dataclass(frozen=True, slots=True)
class Options:
    """Settings for one run of the fake Bridge."""

    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    mode: Mode = Mode.IDLE
    mqtt: bool = False
    broker_host: str = BROKER_HOST
    broker_port: int = MQTT_PORT
    ca_file: Path = CERT_DIR / "ca.pem"


type Runner = Callable[[Options], Awaitable[None]]


def parse_args(argv: Sequence[str]) -> Options:
    """Parse the command line."""
    parser = argparse.ArgumentParser(
        prog="heads-down-sim-bridge",
        description="A fake Bridge that drives a display over local HTTP or over MQTT.",
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help="address to listen on")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="port to listen on")
    parser.add_argument(
        "--mode",
        type=Mode,
        default=Mode.IDLE,
        choices=list(Mode),
        help="the Mode to start in",
    )
    parser.add_argument(
        "--mqtt",
        action="store_true",
        help="publish on an MQTT broker (by default the fake broker) instead of serving HTTP",
    )
    parser.add_argument("--broker-host", default=BROKER_HOST, help="the broker to connect to")
    parser.add_argument("--broker-port", type=int, default=MQTT_PORT, help="the broker's port")
    parser.add_argument(
        "--ca-file", type=Path, default=CERT_DIR / "ca.pem", help="the CA that signed the broker"
    )
    parsed = parser.parse_args(list(argv))
    return Options(
        str(parsed.host),
        int(parsed.port),
        Mode(parsed.mode),
        mqtt=bool(parsed.mqtt),
        broker_host=str(parsed.broker_host),
        broker_port=int(parsed.broker_port),
        ca_file=Path(parsed.ca_file),
    )


def mqtt_config(options: Options) -> MqttConfig:
    """The broker settings for ``--mqtt``. Any user name and password do for the fake broker."""
    return MqttConfig(
        host=options.broker_host,
        port=options.broker_port,
        username="sim-bridge",
        password="sim-bridge",  # noqa: S106 - the fake broker accepts any password
        ca_file=options.ca_file.expanduser(),
        client_id=CLIENT_ID,
        keepalive_s=KEEPALIVE_S,
    )


async def run(options: Options) -> None:  # pragma: no cover - sockets and stdin, checked by hand
    """Serve the display over HTTP or MQTT and read console lines until interrupted."""

    def now() -> datetime:
        return datetime.now(UTC)

    bridge = FakeBridge()
    bridge.set_mode(options.mode, now())

    def answer(method: str, path: str, body: bytes) -> tuple[int, str]:
        reply = handle(bridge, method, path, body, now())
        for command in bridge.received:
            print(f"received {command.to_json()}", flush=True)
        bridge.received.clear()
        for record in bridge.finished:
            print(f"finished {record.to_json()}", flush=True)
        bridge.finished.clear()
        return reply

    if options.mqtt:
        client = build_client(mqtt_config(options), OFFLINE_WILL)
        where = f"mqtts://{options.broker_host}:{options.broker_port}"
        serving = asyncio.create_task(run_over_mqtt(bridge, client, SystemClock()))
    else:
        server = await serve_http(answer, options.host, options.port)
        where = f"http://{options.host}:{options.port}"
        serving = asyncio.create_task(server.serve_forever())

    def stopped(task: asyncio.Task[None]) -> None:
        if not task.cancelled() and (error := task.exception()) is not None:
            print(f"fake Bridge stopped: {error!r}; press Ctrl-C", flush=True)

    serving.add_done_callback(stopped)
    print(f"fake Bridge on {where}; type 'mode <name>' or 'link <live|offline|silent>'", flush=True)
    while line := await asyncio.to_thread(sys.stdin.readline):
        if reply := console_line(bridge, line, now()):
            print(reply, flush=True)
    await serving  # stdin closed (a script or background run): keep serving


def main(argv: Sequence[str] | None = None, *, runner: Runner = run) -> int:
    """Entry point for ``heads-down-sim-bridge``. Returns the process exit code."""
    options = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        asyncio.run(runner(options))
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED
    return 0


if __name__ == "__main__":  # pragma: no cover - module entry point
    sys.exit(main())
