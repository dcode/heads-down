"""The fake Bridge over MQTT, driven by a display's real MQTT client through the fake broker."""

import asyncio
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest
from harness import FakeClock

from heads_down import sim_bridge, sim_broker
from heads_down.bridge import OFFLINE_WILL, Will
from heads_down.config import MqttConfig
from heads_down.contract import (
    BRIDGE_TOPIC,
    COMMAND_TOPIC,
    FINISHED_TOPIC,
    HEARTBEAT_S,
    HEARTBEAT_TOPIC,
    STATE_TOPIC,
    Command,
    CommandName,
    Finished,
    Mode,
    State,
    TimerKind,
    TimerStatus,
    parse_command,
    parse_state,
)
from heads_down.mqtt import AioMqttClient, IncomingMessage, build_client
from heads_down.sim_bridge import FakeBridge
from heads_down.sim_broker import FakeBroker

TASK_ID = sim_bridge.SAMPLE_TASKS[1].id


@pytest.fixture(scope="module")
def certificates(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path, Path]:
    return sim_broker.ensure_certificates(tmp_path_factory.mktemp("certs"))


async def until(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(5):
        while not condition():  # noqa: ASYNC110 - the network has no event to wait on
            await asyncio.sleep(0.01)


class Display:
    """A display's MQTT client that subscribes as the board does and keeps what arrives."""

    def __init__(self, client: AioMqttClient, clock: FakeClock) -> None:
        self.client = client
        self.clock = clock
        self.inbox: list[IncomingMessage] = []
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        await self.client.connect()
        for rule in (BRIDGE_TOPIC, STATE_TOPIC, HEARTBEAT_TOPIC):
            await self.client.subscribe(rule.name, rule.qos)
        self._task = asyncio.create_task(self._collect())

    async def _collect(self) -> None:
        async for message in self.client.messages():
            self.inbox.append(message)

    async def stop(self) -> None:
        await self.client.disconnect()
        if self._task is not None:
            self._task.cancel()

    def on(self, rule_name: str) -> list[bytes]:
        return [m.payload for m in self.inbox if m.topic == rule_name]

    def states(self) -> list[State]:
        return [parse_state(payload) for payload in self.on(STATE_TOPIC.name)]

    def mode(self) -> Mode | None:
        states = self.states()
        return states[-1].mode if states else None

    async def send(self, command: CommandName, task_id: str | None = None) -> None:
        payload = Command(command, self.clock.now(), task_id).to_json()
        await self.client.publish(COMMAND_TOPIC.name, payload, COMMAND_TOPIC.qos)


class Rig:
    """The fake broker on loopback TLS, the fake Bridge on it, and a display."""

    def __init__(self, broker: FakeBroker, port: int, ca: Path) -> None:
        self.broker = broker
        self.port = port
        self.ca = ca
        self.clock = FakeClock()
        self.bridge = FakeBridge()
        self.report: list[str] = []
        self.task: asyncio.Task[None] | None = None
        self._probes = 0
        broker.clock = self.clock.now

    def client(self, client_id: str, will: Will) -> AioMqttClient:
        config = MqttConfig(
            host="localhost",
            port=self.port,
            username="test",
            password="anything",  # noqa: S106 - the fake accepts any password
            ca_file=self.ca,
            client_id=client_id,
            keepalive_s=15,
        )
        return build_client(config, will)

    def display(self) -> Display:
        will = Will("focus/desk/display", "gone", qos=0, retain=False)
        return Display(self.client("display", will), self.clock)

    async def start_bridge(self) -> None:
        client = self.client("fake-bridge", OFFLINE_WILL)
        self.task = asyncio.create_task(
            sim_bridge.run_over_mqtt(self.bridge, client, self.clock, self.report.append)
        )
        assert await self.bridge_status() == b"online"

    async def bridge_status(self) -> bytes:
        """The Bridge status a client subscribing now receives: the retained one, or the next."""
        self._probes += 1
        will = Will("focus/desk/probe", "gone", qos=0, retain=False)
        probe = self.client(f"probe-{self._probes}", will)
        await probe.connect()
        await probe.subscribe(BRIDGE_TOPIC.name, BRIDGE_TOPIC.qos)
        async with asyncio.timeout(5):
            status = (await anext(probe.messages())).payload
        await probe.disconnect()
        return status

    def reported(self, what: str) -> list[str]:
        """The JSON of each message the fake Bridge reported as `what` (`received`, `finished`)."""
        return [line.removeprefix(f"{what} ") for line in self.report if line.startswith(what)]

    async def tick(self, seconds: float = 1) -> None:
        """Move time on, then give the network a moment to carry what that published."""
        await self.clock.advance(seconds)
        await asyncio.sleep(0.05)


@pytest.fixture
async def rig(certificates: tuple[Path, Path, Path]) -> AsyncIterator[Rig]:
    ca, cert, key = certificates
    broker = FakeBroker()
    context = sim_broker.server_context(cert, key)
    server = await asyncio.start_server(broker.serve_mqtt, "127.0.0.1", 0, ssl=context)
    rig = Rig(broker, server.sockets[0].getsockname()[1], ca)
    async with server:
        yield rig
        if rig.task is not None:
            rig.task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await rig.task


async def test_a_display_that_connects_later_sees_online_and_the_idle_state(rig: Rig) -> None:
    await rig.start_bridge()
    display = rig.display()
    await display.start()
    await until(lambda: display.mode() is Mode.IDLE)
    assert display.on(BRIDGE_TOPIC.name) == [b"online"]
    assert display.states()[-1].tasks == sim_bridge.SAMPLE_TASKS
    await display.stop()


def paused(state: State) -> bool:
    return state.timer is not None and state.timer.status is TimerStatus.PAUSED


@pytest.fixture
async def display(rig: Rig) -> AsyncIterator[Display]:
    await rig.start_bridge()
    display = rig.display()
    await display.start()
    await until(lambda: display.mode() is Mode.IDLE)
    yield display
    await display.stop()


async def test_heartbeats_and_the_state_repeat_every_heartbeat(rig: Rig, display: Display) -> None:
    beats = len(display.on(HEARTBEAT_TOPIC.name))
    await rig.tick(HEARTBEAT_S - 1)
    await asyncio.sleep(0.1)
    assert len(display.on(HEARTBEAT_TOPIC.name)) == beats
    states = len(display.states())
    await rig.tick(1)
    await until(lambda: len(display.on(HEARTBEAT_TOPIC.name)) == beats + 1)
    await until(lambda: len(display.states()) == states + 1)


async def test_commands_from_a_display_move_the_fake_bridge(rig: Rig, display: Display) -> None:
    await display.send(CommandName.START_POMODORO, TASK_ID)
    await until(lambda: display.mode() is Mode.FOCUS)
    assert display.states()[-1].task == sim_bridge.SAMPLE_TASKS[1]
    await display.send(CommandName.PAUSE)
    await until(lambda: paused(display.states()[-1]))
    assert [parse_command(line).command for line in rig.reported("received")] == [
        CommandName.START_POMODORO,
        CommandName.PAUSE,
    ]


async def test_stop_pomodoro_over_mqtt_returns_the_display_to_idle(
    rig: Rig, display: Display
) -> None:
    await display.send(CommandName.START_POMODORO, TASK_ID)
    await until(lambda: display.mode() is Mode.FOCUS)
    await display.send(CommandName.STOP_POMODORO)
    await until(lambda: display.mode() is Mode.IDLE)
    assert parse_command(rig.reported("received")[-1]).command is CommandName.STOP_POMODORO


async def test_an_ignored_command_still_republishes_the_state(rig: Rig, display: Display) -> None:
    states = len(display.states())
    await display.send(CommandName.RESUME)  # nothing to resume while idle
    await until(lambda: len(display.states()) == states + 1)
    assert display.mode() is Mode.IDLE


async def test_finished_messages_are_kept_and_bad_payloads_ignored(
    rig: Rig, display: Display
) -> None:
    record = Finished(TimerKind.POMODORO, rig.clock.now(), rig.clock.now(), TASK_ID)
    await display.client.publish(FINISHED_TOPIC.name, record.to_json(), FINISHED_TOPIC.qos)
    await display.client.publish(COMMAND_TOPIC.name, "nonsense", COMMAND_TOPIC.qos)
    await until(lambda: len(rig.report) == 2)
    assert rig.reported("finished") == [record.to_json()]
    assert rig.report[1].startswith(f"ignored a message on {COMMAND_TOPIC.name}")


@pytest.mark.parametrize("mode", list(Mode))
async def test_every_mode_can_be_forced_from_the_console(
    rig: Rig, display: Display, mode: Mode
) -> None:
    sim_bridge.console_line(rig.bridge, f"mode {mode.value}", rig.clock.now())
    await rig.tick()
    await until(lambda: display.mode() is mode)


async def test_a_pomodoro_runs_into_a_break_on_the_wire(rig: Rig, display: Display) -> None:
    await display.send(CommandName.START_POMODORO, TASK_ID)
    await until(lambda: display.mode() is Mode.FOCUS)
    await rig.tick(sim_bridge.POMODORO_S)
    await rig.tick()  # the fake Bridge looks again a second later
    await until(lambda: display.mode() is Mode.BREAK)


async def test_offline_publishes_the_retained_status_and_goes_quiet(
    rig: Rig, display: Display
) -> None:
    sim_bridge.console_line(rig.bridge, "link offline", rig.clock.now())
    await rig.tick()
    await until(lambda: display.on(BRIDGE_TOPIC.name)[-1] == b"offline")
    assert await rig.bridge_status() == b"offline"
    assert rig.broker.handle_http("GET", "/state", b"") == (503, "offline")
    heard = len(display.inbox)
    await rig.tick(HEARTBEAT_S * 3)
    await asyncio.sleep(0.1)
    assert len(display.inbox) == heard

    sim_bridge.console_line(rig.bridge, "link live", rig.clock.now())
    await rig.tick()
    await until(lambda: display.on(BRIDGE_TOPIC.name)[-1] == b"online")
    await until(lambda: len(display.inbox) == heard + 3)  # status, State and a heartbeat
    assert display.inbox[-1].topic == HEARTBEAT_TOPIC.name


async def test_silent_keeps_the_status_online_but_sends_nothing(rig: Rig, display: Display) -> None:
    sim_bridge.console_line(rig.bridge, "link silent", rig.clock.now())
    heard = len(display.inbox)
    await rig.tick(HEARTBEAT_S * 3)
    await asyncio.sleep(0.1)
    assert len(display.inbox) == heard
    assert await rig.bridge_status() == b"online"
    assert rig.broker.handle_http("GET", "/state", b"") == (204, "")

    sim_bridge.console_line(rig.bridge, "link live", rig.clock.now())
    await rig.tick()
    await until(lambda: len(display.inbox) == heard + 2)  # State and a heartbeat at once
    assert display.on(BRIDGE_TOPIC.name) == [b"online"]


async def test_the_esphome_simulator_reads_the_same_state_over_http(
    rig: Rig, display: Display
) -> None:
    status, body = rig.broker.handle_http("GET", "/state", b"")
    assert status == 200
    assert parse_state(body) == display.states()[-1]
    command = Command(CommandName.START_POMODORO, rig.clock.now(), TASK_ID).to_json()
    assert rig.broker.handle_http("POST", "/command", command.encode()) == (202, "")
    await until(lambda: display.mode() is Mode.FOCUS)


async def test_a_clean_stop_publishes_offline(rig: Rig, display: Display) -> None:
    assert rig.task is not None
    rig.task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await rig.task
    rig.task = None
    await until(lambda: display.on(BRIDGE_TOPIC.name)[-1] == b"offline")


# --- the command line ---------------------------------------------------------------------


def test_http_is_still_the_default() -> None:
    options = sim_bridge.parse_args([])
    assert not options.mqtt
    assert sim_bridge.parse_args(["--mqtt"]).mqtt


def test_mqtt_settings_default_to_the_fake_broker() -> None:
    config = sim_bridge.mqtt_config(sim_bridge.parse_args(["--mqtt"]))
    assert (config.host, config.port) == ("localhost", sim_broker.MQTT_PORT)
    assert config.ca_file == (sim_broker.CERT_DIR / "ca.pem").expanduser()
    assert config.client_id == "heads-down-sim-bridge"


def test_mqtt_settings_can_point_elsewhere(tmp_path: Path) -> None:
    options = sim_bridge.parse_args(
        [
            "--mqtt",
            "--broker-host",
            "127.0.0.1",
            "--broker-port",
            "1883",
            "--ca-file",
            str(tmp_path),
        ]
    )
    config = sim_bridge.mqtt_config(options)
    assert (config.host, config.port, config.ca_file) == ("127.0.0.1", 1883, tmp_path)
