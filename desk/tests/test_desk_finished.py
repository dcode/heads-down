"""Finished messages: a countdown that ends while the Link is not live is reported, once."""

import logging
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from desk_harness import (
    DESK_ID,
    FlakyConnection,
    advance_live,
    finished,
    focus,
    open_app,
    publish_state,
    settle,
)

from heads_down.contract import Finished, Mode, State, TaskRef, Timer, TimerKind, TimerStatus
from heads_down_desk.app import RECONNECT_S, DeskApp

if TYPE_CHECKING:
    from pathlib import Path

    import pytest
    from harness import FakeClock, FakeMqttClient, InMemoryBroker
    from nicegui.testing.user import User

TASK = "tasks/report.md"


def at(text: str) -> datetime:
    """A UTC instant on the fake clock's day, from `HH:MM:SS`."""
    return datetime.fromisoformat(f"2026-01-05T{text}").replace(tzinfo=UTC)


async def test_a_pomodoro_that_ends_while_the_bridge_is_silent_is_reported_once(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=40))

    await clock.advance(41)
    await clock.advance(120)

    assert finished(broker) == [Finished(TimerKind.POMODORO, at("08:35:40"), at("09:00:40"), TASK)]


async def test_the_real_start_is_kept_across_a_pause_and_resume(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=1500))
    await advance_live(bridge, clock, 300)
    await publish_state(bridge, focus(clock, left_s=1200, paused=True))
    await advance_live(bridge, clock, 600)
    await publish_state(bridge, focus(clock, left_s=1200))  # resumed at 09:15:00

    await clock.advance(1201)

    assert finished(broker) == [Finished(TimerKind.POMODORO, at("09:00:00"), at("09:35:00"), TASK)]


async def test_a_countdown_first_seen_paused_starts_when_its_elapsed_time_began(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=1000, paused=True))
    await advance_live(bridge, clock, 60)
    await publish_state(bridge, focus(clock, left_s=1000))

    await clock.advance(1001)

    assert finished(broker) == [Finished(TimerKind.POMODORO, at("08:51:40"), at("09:17:40"), TASK)]


async def test_a_new_pomodoro_on_another_task_gets_its_own_start(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=1500))
    await advance_live(bridge, clock, 600)
    other = focus(clock, left_s=1500)
    other = State(Mode.FOCUS, clock.now(), timer=other.timer, task=TaskRef("tasks/b.md", "B"))
    await publish_state(bridge, other)

    await clock.advance(1501)

    assert finished(broker) == [
        Finished(TimerKind.POMODORO, at("09:10:00"), at("09:35:00"), "tasks/b.md")
    ]


async def test_back_to_back_pomodoros_on_one_task_each_get_their_own_start(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=1500))
    await advance_live(bridge, clock, 1500)
    await publish_state(bridge, focus(clock, left_s=1500))  # a new one, at 09:25:00

    await clock.advance(1501)

    assert finished(broker) == [Finished(TimerKind.POMODORO, at("09:25:00"), at("09:50:00"), TASK)]


async def test_a_new_pomodoro_started_and_paused_unseen_gets_its_own_start(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=1500))
    await advance_live(bridge, clock, 1500)
    await publish_state(bridge, focus(clock, left_s=1400, paused=True))  # 100 s into a new one
    await advance_live(bridge, clock, 60)
    await publish_state(bridge, focus(clock, left_s=1400))

    await clock.advance(1401)

    assert finished(broker) == [Finished(TimerKind.POMODORO, at("09:23:20"), at("09:49:20"), TASK)]


async def test_a_break_is_reported_without_a_task(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    timer = Timer(
        TimerKind.BREAK, TimerStatus.RUNNING, 300, ends_at=clock.now() + timedelta(seconds=300)
    )
    await publish_state(
        bridge, State(Mode.BREAK, clock.now(), timer=timer, task=TaskRef(TASK, "Next"))
    )

    await clock.advance(301)

    assert finished(broker) == [Finished(TimerKind.BREAK, at("09:00:00"), at("09:05:00"))]


async def test_a_countdown_that_ends_while_live_is_left_to_the_bridge(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=5))
    await advance_live(bridge, clock, 10)
    await publish_state(bridge, State(Mode.IDLE, clock.now()))

    await clock.advance(120)

    assert finished(broker) == []


async def test_one_that_ends_without_the_broker_is_reported_when_it_returns(
    user: User,
    connection: FlakyConnection,
    bridge: FakeMqttClient,
    broker: InMemoryBroker,
    clock: FakeClock,
):
    await publish_state(bridge, focus(clock, left_s=40))
    connection.refusing = True
    await connection.lose()
    await settle()

    await clock.advance(120)
    assert finished(broker) == []

    connection.refusing = False
    await clock.advance(RECONNECT_S)
    await settle()

    assert finished(broker) == [Finished(TimerKind.POMODORO, at("08:35:40"), at("09:00:40"), TASK)]
    await clock.advance(60)
    assert len(finished(broker)) == 1


async def test_one_that_ends_as_the_connection_silently_dies_is_kept_until_it_returns(
    user: User,
    connection: FlakyConnection,
    bridge: FakeMqttClient,
    broker: InMemoryBroker,
    clock: FakeClock,
):
    await publish_state(bridge, focus(clock, left_s=40))
    await connection.vanish()

    await clock.advance(41)
    assert finished(broker) == []

    await connection.lose()
    await settle()
    await clock.advance(RECONNECT_S)
    await settle()

    assert len(finished(broker)) == 1


def restarted(
    broker: InMemoryBroker, clock: FakeClock, saved: Path
) -> tuple[DeskApp, FlakyConnection]:
    """The app started again: a new process with the same client id and saved files."""
    connection = FlakyConnection(broker.client(DESK_ID, persistent=True))
    return DeskApp(connection, clock, saved=saved), connection


async def test_a_running_countdown_carries_on_after_a_restart(
    bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock, saved: Path, desk: DeskApp
):
    async with open_app(desk):
        await publish_state(bridge, focus(clock, left_s=600))
    await clock.advance(60)

    again, connection = restarted(broker, clock, saved)
    connection.refusing = True
    async with open_app(again) as user:
        await user.should_see("9:00")
        await user.should_see("Write the report")
        await user.should_see("Bridge offline")


async def test_a_pomodoro_that_ends_while_the_app_is_closed_is_reported_not_shown(
    bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock, saved: Path, desk: DeskApp
):
    async with open_app(desk):
        await publish_state(bridge, focus(clock, left_s=40))
    await clock.advance(600)
    # The Bridge restarted meanwhile and knows nothing of the Pomodoro.
    await publish_state(bridge, State(Mode.IDLE, clock.now()))
    await clock.advance(60)

    again, connection = restarted(broker, clock, saved)
    connection.refusing = True
    async with open_app(again) as user:
        await user.should_see("09:11")
        await user.should_not_see(marker="countdown")
        assert finished(broker) == []

        connection.refusing = False
        await clock.advance(RECONNECT_S)
        await settle()

        await user.should_not_see(marker="countdown")
        assert finished(broker) == [
            Finished(TimerKind.POMODORO, at("08:35:40"), at("09:00:40"), TASK)
        ]


async def test_unsent_finished_messages_survive_a_restart(  # noqa: PLR0913, PLR0917 - fixtures
    connection: FlakyConnection,
    bridge: FakeMqttClient,
    broker: InMemoryBroker,
    clock: FakeClock,
    saved: Path,
    desk: DeskApp,
):
    async with open_app(desk):
        await publish_state(bridge, focus(clock, left_s=40))
        connection.refusing = True
        await connection.lose()
        await clock.advance(41)
    await publish_state(bridge, State(Mode.IDLE, clock.now()))

    again, _ = restarted(broker, clock, saved)
    async with open_app(again):
        await clock.advance(RECONNECT_S)
        await settle()
        await clock.advance(60)

    assert finished(broker) == [Finished(TimerKind.POMODORO, at("08:35:40"), at("09:00:40"), TASK)]


async def test_a_reported_countdown_is_not_reported_again_after_a_restart(
    bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock, saved: Path, desk: DeskApp
):
    async with open_app(desk):
        await publish_state(bridge, focus(clock, left_s=40))
        await clock.advance(41)

    again, _ = restarted(broker, clock, saved)
    async with open_app(again):
        await clock.advance(60)

    assert len(finished(broker)) == 1


async def test_the_real_start_survives_a_restart(
    bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock, saved: Path, desk: DeskApp
):
    async with open_app(desk):
        await publish_state(bridge, focus(clock, left_s=1500))
        await advance_live(bridge, clock, 300)
        await publish_state(bridge, focus(clock, left_s=1200, paused=True))
    await advance_live(bridge, clock, 60)
    await publish_state(bridge, focus(clock, left_s=1200))  # resumed at 09:06:00

    again, _ = restarted(broker, clock, saved)
    async with open_app(again):
        await settle()
        await clock.advance(1201)

    assert finished(broker) == [Finished(TimerKind.POMODORO, at("09:00:00"), at("09:26:00"), TASK)]


async def test_a_damaged_saved_file_is_ignored_with_a_warning(
    connection: FlakyConnection, clock: FakeClock, saved: Path, caplog: pytest.LogCaptureFixture
):
    saved.write_text("{not json")

    with caplog.at_level(logging.WARNING):
        desk = DeskApp(connection, clock, saved=saved)
        async with open_app(desk) as user:
            await user.should_see("Bridge offline")

    assert "ignoring" in caplog.text


async def test_nothing_is_carried_on_when_nothing_was_counting_down(
    bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock, saved: Path, desk: DeskApp
):
    async with open_app(desk):
        await publish_state(bridge, State(Mode.IDLE, clock.now()))

    again, connection = restarted(broker, clock, saved)
    connection.refusing = True
    async with open_app(again) as user:
        await user.should_see("Bridge offline")
        await user.should_not_see("Tasks \u203a")


async def test_a_saved_file_of_another_format_is_ignored_with_a_warning(
    connection: FlakyConnection, clock: FakeClock, saved: Path, caplog: pytest.LogCaptureFixture
):
    saved.write_text('{"v": 2, "countdown": null, "unsent": []}')

    with caplog.at_level(logging.WARNING):
        DeskApp(connection, clock, saved=saved)

    assert "format version 2" in caplog.text
