"""After a Meeting: stop the paused Session and offer a new Pomodoro, via the Bridge."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from harness import FakeClock, FakeMqttClient, FakeTaskNotes, InMemoryBroker, Message, TempVault

from heads_down.bridge import Bridge, Will
from heads_down.config import Config, MqttConfig, TaskNotesConfig, VaultConfig
from heads_down.contract import (
    COMMAND_TOPIC,
    STATE_TOPIC,
    Command,
    CommandName,
    Mode,
    State,
    parse_state,
)

TASK = "Tasks/Write report.md"
IDLE_STATUS: dict[str, object] = {
    "success": True,
    "data": {"isRunning": False, "timeRemaining": 1500, "currentSession": None},
}


def pomodoro(remaining_s: int, *, live: bool = True) -> dict[str, object]:
    return {
        "success": True,
        "data": {
            "isRunning": live,
            "timeRemaining": remaining_s,
            "currentSession": {"taskPath": TASK, "plannedDuration": 25, "type": "work"},
        },
    }


def at(clock: FakeClock, minutes: float) -> str:
    """Local `YYYY-MM-DDTHH:MM` for `minutes` after the clock's now."""
    return (clock.now() + timedelta(minutes=minutes)).astimezone().strftime("%Y-%m-%dT%H:%M")


async def settle() -> None:
    for _ in range(10):
        await asyncio.sleep(0)


@pytest.fixture
def config(tmp_path: Path, vault: TempVault) -> Config:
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
        vault=VaultConfig(path=vault.root),
        heartbeat_s=10,
    )


@pytest.fixture
async def display(broker: InMemoryBroker) -> FakeMqttClient:
    client = broker.client("display", persistent=True)
    await client.connect()
    await client.subscribe(STATE_TOPIC.name, qos=1)
    return client


class Desk:
    """A running Bridge plus the display's view of it."""

    def __init__(
        self,
        clock: FakeClock,
        tasknotes: FakeTaskNotes,
        display: FakeMqttClient,
        task: asyncio.Task[None],
    ) -> None:
        self.clock, self.tasknotes, self.display, self.task = clock, tasknotes, display, task

    def state(self) -> State:
        states = [m for m in self.display.received() if m.topic == STATE_TOPIC.name]
        return parse_state(states[-1].payload)

    async def send(self, name: CommandName) -> None:
        command = Command(name, self.clock.now())
        await self.display.publish(COMMAND_TOPIC.name, command.to_json(), COMMAND_TOPIC.qos)
        await settle()

    async def advance(self, seconds: float) -> None:
        await self.clock.advance(seconds)
        await settle()


type Launch = Callable[..., Awaitable[Desk]]


@pytest.fixture
def launch(
    broker: InMemoryBroker,
    clock: FakeClock,
    config: Config,
    tasknotes: FakeTaskNotes,
    display: FakeMqttClient,
) -> Launch:
    """Start a Bridge over the vault; `lead` overrides the Break-in lead time in minutes."""

    async def go(status: dict[str, object] = IDLE_STATUS, *, lead: int | None = None) -> Desk:
        def factory(will: Will) -> FakeMqttClient:
            message = Message(will.topic, will.payload.encode(), will.qos, retain=will.retain)
            return broker.client(config.mqtt.client_id, persistent=True, will=message)

        tasknotes.stub("GET", "/api/pomodoro/status", status)
        tasknotes.stub("POST", "/api/tasks/query", {"success": True, "data": {"tasks": []}})
        used = config if lead is None else replace(config, meeting_lead_minutes=lead)
        task = asyncio.create_task(Bridge(used, factory, clock, tasknotes=tasknotes).run())
        await settle()
        return Desk(clock, tasknotes, display, task)

    return go


STOP = "/api/pomodoro/stop"
START = "/api/pomodoro/start"


async def paused_for_meeting(
    launch: Launch, clock: FakeClock, tasknotes: FakeTaskNotes, vault: TempVault
) -> Desk:
    """A Pomodoro paused from the Break-in of a Meeting that runs from +3 to +30 minutes."""
    vault.write_meeting("sync", "Team sync", at(clock, 3), at(clock, 30))
    desk = await launch(pomodoro(1500))
    tasknotes.stub_ok("POST", "/api/pomodoro/pause")
    tasknotes.stub("GET", "/api/pomodoro/status", pomodoro(1400, live=False))
    await desk.send(CommandName.PAUSE)
    return desk


def stopped_means_idle(tasknotes: FakeTaskNotes) -> None:
    """Once the stop request arrives, TaskNotes reports no Pomodoro."""
    tasknotes.on_call(
        "POST", STOP, lambda: tasknotes.stub("GET", "/api/pomodoro/status", IDLE_STATUS)
    )


async def end_meeting(desk: Desk, tasknotes: FakeTaskNotes) -> None:
    """Run the clock to the end of the paused-for-meeting Meeting, with the stop going through."""
    tasknotes.stub_ok("POST", STOP)
    stopped_means_idle(tasknotes)
    await desk.advance(31 * 60)


async def test_the_paused_session_is_stopped_when_the_meeting_ends_and_a_pomodoro_is_offered(
    launch: Launch, clock: FakeClock, tasknotes: FakeTaskNotes, vault: TempVault
) -> None:
    desk = await paused_for_meeting(launch, clock, tasknotes, vault)
    tasknotes.stub_ok("POST", STOP)

    await desk.advance(60)  # the Meeting has begun, nothing is stopped yet
    assert tasknotes.calls_to("POST", STOP) == []
    assert desk.state().timer is not None
    stopped_means_idle(tasknotes)
    await desk.advance(30 * 60)

    assert len(tasknotes.calls_to("POST", STOP)) == 1
    state = desk.state()
    assert state.mode is Mode.AFTER_MEETING
    assert state.meeting is not None
    assert state.meeting.title == "Team sync"
    assert state.task is not None
    assert state.task.id == TASK
    assert state.timer is None
    desk.task.cancel()


async def test_meeting_soon_and_after_meeting_carry_todays_agenda_and_tasks(
    launch: Launch, clock: FakeClock, tasknotes: FakeTaskNotes, vault: TempVault
) -> None:
    desk = await paused_for_meeting(launch, clock, tasknotes, vault)
    listed = {"success": True, "data": {"tasks": [{"id": TASK, "title": "Write report"}]}}
    tasknotes.stub("POST", "/api/tasks/query", listed)

    await desk.advance(10)
    soon = desk.state()
    await end_meeting(desk, tasknotes)
    after = desk.state()

    for state, mode in ((soon, Mode.MEETING_SOON), (after, Mode.AFTER_MEETING)):
        assert state.mode is mode
        assert [item.title for item in state.agenda] == ["Team sync"]
        assert [t.id for t in state.tasks] == [TASK]
    desk.task.cancel()


async def test_accepting_the_offer_starts_a_pomodoro_on_the_same_task(
    launch: Launch, clock: FakeClock, tasknotes: FakeTaskNotes, vault: TempVault
) -> None:
    desk = await paused_for_meeting(launch, clock, tasknotes, vault)
    await end_meeting(desk, tasknotes)
    state = desk.state()
    assert state.mode is Mode.AFTER_MEETING
    offered = state.task
    tasknotes.stub_ok("POST", START)
    tasknotes.stub("GET", "/api/pomodoro/status", pomodoro(1500))
    assert offered is not None
    command = Command(CommandName.START_POMODORO, clock.now(), task_id=offered.id)
    await desk.display.publish(COMMAND_TOPIC.name, command.to_json(), COMMAND_TOPIC.qos)
    await settle()

    assert tasknotes.calls_to("POST", START)[0].body == {"taskId": TASK}
    assert desk.state().mode is Mode.FOCUS
    desk.task.cancel()


async def test_dismiss_returns_to_idle_and_stays_there(
    launch: Launch, clock: FakeClock, tasknotes: FakeTaskNotes, vault: TempVault
) -> None:
    desk = await paused_for_meeting(launch, clock, tasknotes, vault)
    await end_meeting(desk, tasknotes)
    assert desk.state().mode is Mode.AFTER_MEETING

    await desk.send(CommandName.DISMISS)
    assert desk.state().mode is Mode.IDLE
    await desk.advance(60)

    assert desk.state().mode is Mode.IDLE
    desk.task.cancel()


async def test_dismiss_outside_after_meeting_is_ignored(
    launch: Launch, clock: FakeClock, tasknotes: FakeTaskNotes, vault: TempVault
) -> None:
    desk = await launch(pomodoro(1500))

    await desk.send(CommandName.DISMISS)

    assert desk.state().mode is Mode.FOCUS
    desk.task.cancel()


async def test_a_meeting_with_nothing_paused_offers_no_task_and_stops_nothing(
    launch: Launch, clock: FakeClock, tasknotes: FakeTaskNotes, vault: TempVault
) -> None:
    vault.write_meeting("sync", "Team sync", at(clock, 3), at(clock, 10))
    desk = await launch()

    await desk.advance(11 * 60)

    state = desk.state()
    assert state.mode is Mode.AFTER_MEETING
    assert state.task is None
    assert tasknotes.calls_to("POST", STOP) == []
    desk.task.cancel()


async def test_a_pomodoro_running_normally_is_not_stopped_when_the_meeting_ends(
    launch: Launch, clock: FakeClock, tasknotes: FakeTaskNotes, vault: TempVault
) -> None:
    vault.write_meeting("sync", "Team sync", at(clock, 3), at(clock, 10))
    desk = await launch(pomodoro(1500))  # never paused; "not now" keeps it going
    await desk.send(CommandName.NOT_NOW)
    tasknotes.stub("GET", "/api/pomodoro/status", pomodoro(900))

    await desk.advance(11 * 60)

    assert tasknotes.calls_to("POST", STOP) == []
    assert desk.state().mode is Mode.FOCUS
    desk.task.cancel()


async def test_a_pomodoro_paused_before_the_break_in_is_not_stopped(
    launch: Launch, clock: FakeClock, tasknotes: FakeTaskNotes, vault: TempVault
) -> None:
    vault.write_meeting("sync", "Team sync", at(clock, 3), at(clock, 10))
    desk = await launch(pomodoro(1000, live=False))  # already paused when the Break-in opens

    await desk.advance(11 * 60)

    assert tasknotes.calls_to("POST", STOP) == []
    assert desk.state().mode is Mode.FOCUS
    desk.task.cancel()


async def test_a_pomodoro_resumed_during_the_meeting_is_left_running(
    launch: Launch, clock: FakeClock, tasknotes: FakeTaskNotes, vault: TempVault
) -> None:
    desk = await paused_for_meeting(launch, clock, tasknotes, vault)
    tasknotes.stub_ok("POST", "/api/pomodoro/resume")
    tasknotes.stub("GET", "/api/pomodoro/status", pomodoro(1300))
    await desk.send(CommandName.RESUME)

    await desk.advance(31 * 60)

    assert tasknotes.calls_to("POST", STOP) == []
    assert desk.state().mode is Mode.FOCUS
    desk.task.cancel()


@pytest.mark.parametrize(
    "extra",
    [{"cancelled": True}, {"response": "declined"}],
    ids=["cancelled", "declined"],
)
async def test_skipped_meetings_stop_nothing_and_never_show_after_meeting(
    launch: Launch,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    vault: TempVault,
    extra: dict[str, object],
) -> None:
    vault.write_meeting("sync", "Team sync", at(clock, 3), at(clock, 10), **extra)
    desk = await launch(pomodoro(1000, live=False))

    await desk.advance(11 * 60)

    assert tasknotes.calls_to("POST", STOP) == []
    assert desk.state().mode is Mode.FOCUS
    desk.task.cancel()


async def test_a_meeting_cancelled_while_underway_does_not_stop_the_session(
    launch: Launch, clock: FakeClock, tasknotes: FakeTaskNotes, vault: TempVault
) -> None:
    desk = await paused_for_meeting(launch, clock, tasknotes, vault)
    await desk.advance(5 * 60)
    vault.write_meeting("sync", "Team sync", at(clock, -2), at(clock, 25), cancelled=True)

    await desk.advance(31 * 60)

    assert tasknotes.calls_to("POST", STOP) == []
    assert desk.state().mode is Mode.FOCUS
    desk.task.cancel()


async def test_a_failed_stop_is_retried_on_the_next_beat(
    launch: Launch, clock: FakeClock, tasknotes: FakeTaskNotes, vault: TempVault
) -> None:
    desk = await paused_for_meeting(launch, clock, tasknotes, vault)
    tasknotes.stub("POST", STOP, {"success": False, "error": "busy"})
    await desk.advance(31 * 60)
    assert desk.state().mode is Mode.FOCUS

    tasknotes.stub_ok("POST", STOP)
    stopped_means_idle(tasknotes)
    await desk.advance(30)

    assert desk.state().mode is Mode.AFTER_MEETING
    desk.task.cancel()
