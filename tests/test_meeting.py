"""Meeting break-in: the `meeting-soon` Mode, driven through the Bridge boundary."""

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
    TimerStatus,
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


async def test_meeting_soon_starts_at_the_lead_time_with_the_meeting(
    launch: Launch,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    vault: TempVault,
) -> None:
    vault.write_meeting("sync", "Team sync", at(clock, 7), at(clock, 37))
    desk = await launch()
    assert desk.state().mode is Mode.IDLE

    await desk.advance(120)  # five minutes to go: the next poll notices

    state = desk.state()
    assert state.mode is Mode.MEETING_SOON
    assert state.meeting is not None
    assert state.meeting.title == "Team sync"
    assert state.meeting.start == at(clock, 5)
    assert state.timer is None
    desk.task.cancel()


async def test_nothing_happens_before_the_lead_time(
    launch: Launch,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    vault: TempVault,
) -> None:
    vault.write_meeting("sync", "Team sync", at(clock, 7), at(clock, 37))
    desk = await launch()

    await desk.advance(60)

    assert desk.state().mode is Mode.IDLE
    desk.task.cancel()


async def test_the_lead_time_is_configurable(
    launch: Launch,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    vault: TempVault,
) -> None:
    vault.write_meeting("sync", "Team sync", at(clock, 12), at(clock, 40))
    desk = await launch(lead=10)
    assert desk.state().mode is Mode.IDLE

    await desk.advance(120)

    assert desk.state().mode is Mode.MEETING_SOON
    desk.task.cancel()


@pytest.mark.parametrize(
    "extra",
    [{"cancelled": True}, {"response": "declined"}],
    ids=["cancelled", "declined"],
)
async def test_cancelled_and_declined_meetings_never_trigger_it(
    launch: Launch,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    vault: TempVault,
    extra: dict[str, object],
) -> None:
    vault.write_meeting("sync", "Team sync", at(clock, 3), at(clock, 30), **extra)
    desk = await launch()

    await desk.advance(60)

    assert desk.state().mode is Mode.IDLE
    desk.task.cancel()


async def test_time_blocks_never_trigger_it(
    launch: Launch,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    vault: TempVault,
) -> None:
    local = clock.now().astimezone() + timedelta(minutes=3)
    end = local + timedelta(minutes=30)
    vault.write_daily(
        local.strftime("%Y-%m-%d"),
        [
            {
                "title": "Deep work",
                "startTime": local.strftime("%H:%M"),
                "endTime": end.strftime("%H:%M"),
            }
        ],
    )
    desk = await launch()

    await desk.advance(60)

    assert desk.state().mode is Mode.IDLE
    desk.task.cancel()


async def test_a_running_pomodoro_keeps_counting_and_is_never_paused_on_its_own(
    launch: Launch,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    vault: TempVault,
) -> None:
    vault.write_meeting("sync", "Team sync", at(clock, 6), at(clock, 36))
    desk = await launch(pomodoro(1500))

    await desk.advance(90)
    await desk.advance(60)  # the Meeting is now 3.5 minutes away, and nobody tapped anything

    state = desk.state()
    assert state.mode is Mode.MEETING_SOON
    assert state.meeting is not None
    assert state.task is not None
    assert state.task.id == TASK
    assert state.timer is not None
    assert state.timer.status is TimerStatus.RUNNING
    assert state.timer.ends_at is not None
    assert tasknotes.calls_to("POST", "/api/pomodoro/pause") == []
    desk.task.cancel()


async def test_pause_for_meeting_pauses_the_pomodoro_and_stays_meeting_soon(
    launch: Launch,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    vault: TempVault,
) -> None:
    vault.write_meeting("sync", "Team sync", at(clock, 3), at(clock, 30))
    desk = await launch(pomodoro(1500))
    tasknotes.stub_ok("POST", "/api/pomodoro/pause")
    tasknotes.stub("GET", "/api/pomodoro/status", pomodoro(1400, live=False))

    await desk.send(CommandName.PAUSE)

    assert len(tasknotes.calls_to("POST", "/api/pomodoro/pause")) == 1
    state = desk.state()
    assert state.mode is Mode.MEETING_SOON
    assert state.timer is not None
    assert state.timer.status is TimerStatus.PAUSED
    assert state.timer.remaining_s == 1400
    desk.task.cancel()


async def test_not_now_dismisses_the_break_in_and_leaves_the_pomodoro_running(
    launch: Launch,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    vault: TempVault,
) -> None:
    vault.write_meeting("sync", "Team sync", at(clock, 3), at(clock, 30))
    desk = await launch(pomodoro(1500))
    assert desk.state().mode is Mode.MEETING_SOON

    await desk.send(CommandName.NOT_NOW)

    state = desk.state()
    assert state.mode is Mode.FOCUS
    assert state.timer is not None
    assert state.timer.status is TimerStatus.RUNNING
    assert tasknotes.calls_to("POST", "/api/pomodoro/pause") == []
    await desk.advance(60)  # later polls and heartbeats do not bring it back
    assert desk.state().mode is Mode.FOCUS
    desk.task.cancel()


async def test_not_now_while_idle_returns_to_idle_and_a_later_meeting_still_breaks_in(
    launch: Launch,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    vault: TempVault,
) -> None:
    vault.write_meeting("sync", "Team sync", at(clock, 3), at(clock, 10))
    vault.write_meeting("review", "Review", at(clock, 12), at(clock, 40))
    desk = await launch()
    assert desk.state().mode is Mode.MEETING_SOON

    await desk.send(CommandName.NOT_NOW)
    assert desk.state().mode is Mode.IDLE

    await desk.advance(420)  # Team sync has begun; Review is now five minutes away
    state = desk.state()
    assert state.mode is Mode.MEETING_SOON
    assert state.meeting is not None
    assert state.meeting.title == "Review"
    desk.task.cancel()


async def test_not_now_without_a_break_in_is_ignored(
    launch: Launch,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    vault: TempVault,
) -> None:
    desk = await launch()

    await desk.send(CommandName.NOT_NOW)
    vault.write_meeting("sync", "Team sync", at(clock, 3), at(clock, 30))
    await desk.advance(60)  # an early tap must not pre-dismiss a Meeting that appears later

    assert desk.state().mode is Mode.MEETING_SOON
    desk.task.cancel()


async def test_the_break_in_ends_when_the_meeting_starts(
    launch: Launch,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    vault: TempVault,
) -> None:
    vault.write_meeting("sync", "Team sync", at(clock, 2), at(clock, 30))
    desk = await launch()
    assert desk.state().mode is Mode.MEETING_SOON

    await desk.advance(120)

    assert desk.state().mode is Mode.IDLE
    desk.task.cancel()


async def test_a_meeting_added_after_start_up_is_picked_up_on_a_later_poll(
    launch: Launch,
    clock: FakeClock,
    tasknotes: FakeTaskNotes,
    vault: TempVault,
) -> None:
    desk = await launch()
    vault.write_meeting("sync", "Team sync", at(clock, 3), at(clock, 30))

    await desk.advance(10)

    assert desk.state().mode is Mode.MEETING_SOON
    desk.task.cancel()
