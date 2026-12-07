"""Focus: the countdown and Task, running and paused, with Pause and Resume."""

import logging
from typing import TYPE_CHECKING

from desk_harness import commands, focus, publish_state, settle, simulate
from nicegui import ui

from heads_down.contract import STATE_TOPIC, CommandName, Mode, State
from heads_down_desk.ui import install

if TYPE_CHECKING:
    import pytest
    from harness import FakeClock, FakeMqttClient, InMemoryBroker
    from nicegui.testing.user import User

    from heads_down_desk.app import DeskApp


async def test_running_pomodoro_shows_countdown_and_task(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=1500, title="Write the report"))

    await user.should_see("25:00")
    await user.should_see("Write the report")
    await user.should_see("Pause")


async def test_countdown_runs_locally_without_messages(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=1500))

    await clock.advance(61)

    await user.should_see("23:59")


async def test_countdown_stops_at_zero(user: User, bridge: FakeMqttClient, clock: FakeClock):
    await publish_state(bridge, focus(clock, left_s=3))

    await clock.advance(10)

    await user.should_see("0:00")


async def test_paused_pomodoro_holds_its_time_and_offers_resume(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=754, paused=True))

    await clock.advance(30)

    await user.should_see("12:34")
    await user.should_see("Resume")
    await user.should_not_see("Pause")


async def test_pause_sends_a_pause_command(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, focus(clock))
    await clock.advance(5)

    user.find(marker="control").click()
    await settle()

    [command] = commands(broker)
    assert command.command is CommandName.PAUSE
    assert command.sent_at == clock.now()


async def test_resume_sends_a_resume_command(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=600, paused=True))

    user.find("Resume").click()
    await settle()

    assert [c.command for c in commands(broker)] == [CommandName.RESUME]


async def test_a_new_state_replaces_the_page(user: User, bridge: FakeMqttClient, clock: FakeClock):
    await publish_state(bridge, focus(clock, left_s=600))
    await publish_state(bridge, focus(clock, left_s=600, paused=True))

    await user.should_see("Resume")
    await user.should_not_see("Pause")


async def test_waits_for_the_bridge_before_the_first_state(user: User):
    await user.should_see("Waiting for the Bridge")
    await user.should_not_see(marker="control")


async def test_a_mode_without_its_own_page_is_named(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, focus(clock))
    await publish_state(bridge, State(Mode.DISCONNECTED, clock.now()))

    await user.should_see("disconnected")
    await user.should_not_see(marker="countdown")


async def test_retained_state_shows_as_soon_as_the_app_starts(
    desk: DeskApp, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=300, title="Already running"))

    async with simulate(lambda: install(desk)) as user:
        await user.open("/")
        await settle()

        await user.should_see("5:00")
        await user.should_see("Already running")


async def test_a_state_that_breaks_the_contract_is_ignored(
    user: User,
    bridge: FakeMqttClient,
    clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
):
    await publish_state(bridge, focus(clock, title="Still here"))

    with caplog.at_level(logging.WARNING):
        await bridge.publish(STATE_TOPIC.name, b'{"v": 1, "mode": "focus"}', 1, retain=True)
        await settle()

    await user.should_see("Still here")
    assert "breaks the contract" in caplog.text


async def test_the_window_shows_the_same_screen_to_every_client(
    desk: DeskApp, bridge: FakeMqttClient, clock: FakeClock
):
    async with simulate(lambda: install(desk)) as first:
        await first.open("/")
        await settle()
        await publish_state(bridge, focus(clock, title="Shared"))
        await first.should_see("Shared")

        # A reload, as the native window does after sleep, builds the page again.
        await first.open("/")
        await first.should_see("Shared")
        assert len(first.find(ui.button).elements) == 1
