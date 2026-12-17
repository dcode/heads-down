"""Stopping a Pomodoro early: hold Pause (or Shift+S), then confirm to send `stop_pomodoro`."""

from typing import TYPE_CHECKING

from desk_harness import commands, focus, press, publish_state, rest, settle

from heads_down.contract import STALENESS_TIMEOUT_S, CommandName, Mode, State

if TYPE_CHECKING:
    from harness import FakeClock, FakeMqttClient, InMemoryBroker
    from nicegui.testing.user import User


def hold(user: User) -> None:
    """Hold the focus Page's button for long enough, as the browser reports it."""
    user.find(marker="hold").trigger("hold")


async def test_pause_says_it_can_be_held_to_stop(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, focus(clock))

    await user.should_see("Hold to stop")
    await user.should_not_see("Stop this Pomodoro?")


async def test_holding_pause_and_confirming_sends_stop_pomodoro(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, focus(clock))
    await clock.advance(5)

    hold(user)
    await user.should_see("Stop this Pomodoro?")
    await user.should_see("Keep going")
    assert commands(broker) == []

    user.find(marker="stop").click()
    await settle()

    [command] = commands(broker)
    assert command.command is CommandName.STOP_POMODORO
    assert command.task_id is None
    assert command.sent_at == clock.now()
    await user.should_not_see("Stop this Pomodoro?")


async def test_keep_going_closes_the_confirmation_and_sends_nothing(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, focus(clock))
    hold(user)

    user.find(marker="keep-going").click()
    await settle()

    await user.should_not_see("Stop this Pomodoro?")
    await user.should_see(marker="countdown")
    assert commands(broker) == []


async def test_a_paused_pomodoro_can_be_stopped(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, focus(clock, left_s=600, paused=True))

    hold(user)
    user.find(marker="stop").click()
    await settle()

    assert [c.command for c in commands(broker)] == [CommandName.STOP_POMODORO]


async def test_shift_s_is_the_keyboard_long_press_and_escape_keeps_going(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, focus(clock))

    press(user, "s")
    await user.should_not_see("Stop this Pomodoro?")

    press(user, "S", shift=True)
    await user.should_see("Stop this Pomodoro?")

    press(user, "ArrowDown")  # no looking away from behind the confirmation
    press(user, "Escape")
    await user.should_not_see("Stop this Pomodoro?")
    await user.should_see(marker="countdown")
    assert commands(broker) == []


async def test_stopping_is_only_offered_on_the_focus_page(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, rest(clock))
    press(user, "S", shift=True)
    await user.should_not_see("Stop this Pomodoro?")

    await publish_state(bridge, focus(clock))
    press(user, "ArrowDown")
    press(user, "S", shift=True)
    await user.should_not_see("Stop this Pomodoro?")


async def test_stopping_is_disabled_unless_the_link_is_live(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, focus(clock))
    await clock.advance(STALENESS_TIMEOUT_S + 1)
    await user.should_see("Bridge not responding")

    await user.should_not_see("Hold to stop")
    hold(user)
    press(user, "S", shift=True)

    await user.should_not_see("Stop this Pomodoro?")
    assert commands(broker) == []


async def test_the_confirmation_cannot_stop_once_the_link_is_lost(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, focus(clock))
    hold(user)

    await clock.advance(STALENESS_TIMEOUT_S + 1)
    user.find(marker="stop").click()
    await settle()

    assert commands(broker) == []


async def test_the_confirmation_closes_when_the_mode_changes(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, focus(clock))
    hold(user)
    await user.should_see("Stop this Pomodoro?")

    await publish_state(bridge, State(Mode.IDLE, clock.now()))

    await user.should_not_see("Stop this Pomodoro?")
    await publish_state(bridge, focus(clock))
    await user.should_not_see("Stop this Pomodoro?")
