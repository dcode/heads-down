"""Looking away: the idle Pages over a running countdown, the chip and the way back."""

from typing import TYPE_CHECKING

from desk_harness import advance_live, commands, focus, press, publish_state, rest, settle

from heads_down.contract import AgendaItem, AgendaKind, Mode, State, TaskRef

if TYPE_CHECKING:
    from harness import FakeClock, FakeMqttClient, InMemoryBroker
    from nicegui.testing.user import User

TASKS = (TaskRef("tasks/report.md", "Write the report"), TaskRef("tasks/inbox.md", "Clear inbox"))
AGENDA = (AgendaItem(AgendaKind.MEETING, "Sprint planning", "10:30", "11:00"),)


def with_day(state: State) -> State:
    """The State with today's agenda and Tasks, as the Bridge sends them in every Mode."""
    return State(
        state.mode,
        state.sent_at,
        timer=state.timer,
        task=state.task,
        agenda=AGENDA,
        tasks=TASKS,
        skip_break_allowed=state.skip_break_allowed,
    )


async def test_the_handle_shows_the_agenda_while_the_pomodoro_runs_on(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, with_day(focus(clock, left_s=1500)))

    user.find(marker="look-away").click()

    await user.should_see("Sprint planning")
    await user.should_not_see(marker="countdown")
    await user.should_see(marker="chip")
    await user.should_see("25:00")
    await advance_live(bridge, clock, 61)
    await user.should_see("23:59")


async def test_the_down_arrow_looks_away_from_a_break(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, with_day(rest(clock, left_s=240)))

    press(user, "ArrowDown")

    await user.should_see("Sprint planning")
    await user.should_not_see(marker="break-countdown")
    await user.should_see("4:00")


async def test_the_chip_returns_to_the_timer(user: User, bridge: FakeMqttClient, clock: FakeClock):
    await publish_state(bridge, with_day(focus(clock)))
    press(user, "ArrowDown")

    user.find(marker="chip").click()

    await user.should_see(marker="countdown")
    await user.should_not_see(marker="chip")
    await user.should_not_see("Sprint planning")


async def test_escape_and_the_up_arrow_return_to_the_timer(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, with_day(focus(clock)))

    press(user, "ArrowDown")
    press(user, "Escape")
    await user.should_see(marker="countdown")

    press(user, "ArrowDown")
    press(user, "ArrowUp")
    await user.should_see(marker="countdown")
    await user.should_not_see(marker="chip")


async def test_the_idle_pages_can_be_browsed_while_looking_away(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, with_day(focus(clock)))
    press(user, "ArrowDown")

    press(user, "ArrowRight")
    await user.should_see("Clear inbox")
    user.find(marker="forward").click()
    await user.should_see("Low Light")
    await user.should_see(marker="back")
    await user.should_see(marker="chip")

    user.find(marker="chip").click()
    press(user, "ArrowDown")
    await user.should_see("Sprint planning")


async def test_tasks_cannot_be_started_while_looking_away(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, with_day(focus(clock)))
    press(user, "ArrowDown")
    press(user, "ArrowRight")
    await user.should_see("Clear inbox")

    user.find(marker="task-2").click()
    user.find(marker="task-1").trigger("click")
    await settle()

    assert commands(broker) == []
    await user.should_not_see("Click one to start a Pomodoro")


async def test_a_new_state_in_the_same_mode_keeps_the_user_looking_away(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, with_day(focus(clock, left_s=600)))
    press(user, "ArrowDown")
    press(user, "ArrowRight")

    await publish_state(bridge, with_day(focus(clock, left_s=600, paused=True)))

    await user.should_see("Clear inbox")
    await user.should_see(marker="chip")


async def test_a_mode_change_returns_to_the_right_page(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, with_day(focus(clock)))
    press(user, "ArrowDown")

    await publish_state(bridge, with_day(rest(clock, left_s=300)))

    await user.should_see(marker="break-countdown")
    await user.should_not_see(marker="chip")
    await user.should_not_see("Sprint planning")


async def test_returning_to_idle_after_looking_away_shows_the_agenda_without_a_chip(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, with_day(rest(clock)))
    press(user, "ArrowDown")
    press(user, "ArrowRight")

    await publish_state(bridge, State(Mode.IDLE, clock.now(), agenda=AGENDA, tasks=TASKS))

    await user.should_see("Sprint planning")
    await user.should_not_see(marker="chip")
    press(user, "ArrowRight")
    await user.should_see("Click one to start a Pomodoro")


async def test_there_is_nothing_to_look_away_from_elsewhere(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, State(Mode.IDLE, clock.now(), agenda=AGENDA, tasks=TASKS))

    press(user, "ArrowDown")
    press(user, "ArrowRight")
    press(user, "ArrowUp")
    press(user, "Escape")

    await user.should_see("Click one to start a Pomodoro")
    await user.should_not_see(marker="chip")


async def test_the_chip_says_when_the_pomodoro_is_paused(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, with_day(focus(clock, left_s=600, paused=True)))

    press(user, "ArrowDown")

    await user.should_see("10:00 paused")


async def test_an_older_bridge_still_shows_the_last_lists_while_looking_away(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, State(Mode.IDLE, clock.now(), agenda=AGENDA, tasks=TASKS))
    await publish_state(bridge, focus(clock))  # an older Bridge sends no lists outside idle

    press(user, "ArrowDown")
    await user.should_see("Sprint planning")
    press(user, "ArrowRight")
    await user.should_see("Clear inbox")

    await publish_state(bridge, rest(clock))
    press(user, "ArrowDown")
    await user.should_see("Sprint planning")
