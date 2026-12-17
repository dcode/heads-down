"""The Link: live, stale and offline, the disconnected clock, disabled controls and reconnecting."""

import logging
from typing import TYPE_CHECKING

from desk_harness import (
    bridge_status,
    commands,
    focus,
    heartbeat,
    publish_state,
    settle,
)

from heads_down.contract import CommandName, Mode, State
from heads_down_desk.app import RECONNECT_S

if TYPE_CHECKING:
    import pytest
    from desk_harness import FlakyConnection
    from harness import FakeClock, FakeMqttClient, InMemoryBroker
    from nicegui.testing.user import User

    from heads_down_desk.app import DeskApp

TIMEOUT_S = 30
"""The contract's default staleness timeout."""


async def test_shows_a_clock_until_the_bridge_is_heard(user: User):
    await user.should_see("09:00")
    await user.should_see("Monday, Jan 5")
    await user.should_see("Bridge offline")
    await user.should_not_see(marker="control")


async def test_the_clock_moves_on(user: User, clock: FakeClock):
    await clock.advance(61)

    await user.should_see("09:01")


async def test_a_state_makes_the_link_live(user: User, bridge: FakeMqttClient, clock: FakeClock):
    await publish_state(bridge, focus(clock))

    await user.should_not_see("Bridge offline")
    await user.should_not_see("Bridge not responding")


async def test_a_quiet_bridge_turns_the_link_stale_and_the_countdown_runs_on(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=1500))

    await clock.advance(TIMEOUT_S)
    await user.should_not_see("Bridge not responding")
    await clock.advance(1)

    await user.should_see("Bridge not responding")
    await user.should_see("24:29")


async def test_heartbeats_keep_the_link_live(user: User, bridge: FakeMqttClient, clock: FakeClock):
    await publish_state(bridge, focus(clock))

    for _ in range(4):
        await clock.advance(10)
        await heartbeat(bridge)

    await user.should_not_see("Bridge not responding")


async def test_pause_is_disabled_until_the_link_is_live_again(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, focus(clock))
    await clock.advance(TIMEOUT_S + 1)

    user.find(marker="control").click()
    await settle()
    assert commands(broker) == []

    await heartbeat(bridge)
    user.find(marker="control").click()
    await settle()
    assert [c.command for c in commands(broker)] == [CommandName.PAUSE]


async def test_bridge_offline_status_shows_at_once_and_the_countdown_runs_on(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=600))

    await bridge_status(bridge, "offline")

    await user.should_see("Bridge offline")
    await user.should_see("10:00")


async def test_bridge_back_online_waits_for_a_sign_of_life(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=600))
    await bridge_status(bridge, "offline")

    await bridge_status(bridge, "online")
    await user.should_see("Bridge offline")

    await heartbeat(bridge)
    await user.should_not_see("Bridge offline")


async def test_a_paused_pomodoro_gives_way_to_the_clock_when_the_link_is_lost(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=600, paused=True))

    await clock.advance(TIMEOUT_S + 1)

    await user.should_see("Bridge not responding")
    await user.should_see("09:00")
    await user.should_not_see("Resume")


async def test_a_countdown_that_ends_without_the_bridge_gives_way_to_the_clock(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=40))

    await clock.advance(41)

    await user.should_see("Bridge not responding")
    await user.should_not_see(marker="countdown")


async def test_a_countdown_that_ends_while_live_stays_until_the_next_state(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=5))

    await clock.advance(6)

    await user.should_see("0:00")


async def test_reconnects_after_losing_the_broker(
    user: User, connection: FlakyConnection, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=600, title="Before"))

    await connection.lose()
    await settle()
    await user.should_see("Bridge offline")
    await publish_state(bridge, focus(clock, left_s=590, title="While away"))

    await clock.advance(RECONNECT_S)
    await settle()

    await user.should_see("While away")
    await user.should_not_see("Bridge offline")


async def test_keeps_trying_while_the_broker_is_unreachable(
    user: User, connection: FlakyConnection, bridge: FakeMqttClient, clock: FakeClock
):
    connection.refusing = True
    await connection.lose()
    await settle()

    await clock.advance(RECONNECT_S * 3)
    await user.should_see("Bridge offline")

    connection.refusing = False
    await clock.advance(RECONNECT_S)
    await settle()
    await publish_state(bridge, State(Mode.IDLE, clock.now()))

    await user.should_see("Tasks \u203a")


async def test_after_sleep_an_old_retained_state_is_not_taken_as_live(
    user: User, connection: FlakyConnection, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=300))
    # The Mac sleeps; the Bridge dies meanwhile without its will reaching the broker yet.
    connection.refusing = True
    await connection.lose()
    await clock.advance(900)

    connection.refusing = False
    await clock.advance(RECONNECT_S)
    await settle()

    # The broker resends the retained State, whose countdown ran out long ago.
    await user.should_see("Bridge not responding")
    await user.should_not_see(marker="countdown")


async def test_after_recovery_an_expired_state_waits_for_a_fresh_one(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=300))
    await clock.advance(400)

    await heartbeat(bridge)
    await user.should_not_see("Bridge not responding")
    await user.should_not_see("Bridge offline")
    await user.should_not_see(marker="countdown")
    await user.should_see("Waiting for the Bridge")

    await publish_state(bridge, State(Mode.IDLE, clock.now()))
    await user.should_see("Tasks \u203a")


async def test_a_recent_retained_state_after_reconnecting_is_live(
    user: User, connection: FlakyConnection, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=600))
    await connection.lose()
    await settle()

    await clock.advance(RECONNECT_S)
    await settle()

    await user.should_see("9:55")
    await user.should_not_see("Bridge offline")
    await user.should_not_see("Bridge not responding")


async def test_pause_resume_and_stop_are_never_sent_unless_live(
    desk: DeskApp, user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, focus(clock))
    await bridge_status(bridge, "offline")

    await desk.send(CommandName.PAUSE)
    await desk.send(CommandName.RESUME)
    await desk.send(CommandName.STOP_POMODORO)

    assert commands(broker) == []


async def test_other_commands_go_out_while_the_link_is_not_live(
    desk: DeskApp, user: User, broker: InMemoryBroker
):
    await desk.send(CommandName.NOT_NOW)

    assert [c.command for c in commands(broker)] == [CommandName.NOT_NOW]


async def test_a_command_without_a_broker_is_dropped(
    desk: DeskApp,
    user: User,
    connection: FlakyConnection,
    broker: InMemoryBroker,
    caplog: pytest.LogCaptureFixture,
):
    await connection.lose()
    await settle()

    with caplog.at_level(logging.WARNING):
        await desk.send(CommandName.DISMISS)

    assert commands(broker) == []
    assert "not sent" in caplog.text
