"""Idle: the agenda with a now line, today's Tasks and the now-playing Page."""

from datetime import datetime
from typing import TYPE_CHECKING

import pytest
from desk_harness import bridge_status, commands, focus, publish_state, settle
from harness import FakeClock
from nicegui import ui

from heads_down.contract import AgendaItem, AgendaKind, CommandName, Mode, State, TaskRef

if TYPE_CHECKING:
    from harness import FakeMqttClient, InMemoryBroker
    from nicegui.testing.user import User


@pytest.fixture
def clock() -> FakeClock:
    """A clock at 10:04 local time on Monday 5 January, whatever the machine's zone."""
    return FakeClock(datetime(2026, 1, 5, 10, 4).astimezone())


def meeting(title: str, start: str, end: str) -> AgendaItem:
    return AgendaItem(AgendaKind.MEETING, title, start, end)


def block(title: str, start: str, end: str) -> AgendaItem:
    return AgendaItem(AgendaKind.TIME_BLOCK, title, start, end)


def idle(
    clock: FakeClock, *, agenda: tuple[AgendaItem, ...] = (), tasks: tuple[TaskRef, ...] = ()
) -> State:
    return State(Mode.IDLE, clock.now(), agenda=agenda, tasks=tasks)


TASKS = (TaskRef("tasks/report.md", "Write the report"), TaskRef("tasks/inbox.md", "Clear inbox"))


def press(user: User, key: str, action: str = "keydown") -> None:
    """Press (or release) a key anywhere in the window."""
    user.find(ui.keyboard).trigger(
        "key",
        {
            "action": action,
            "key": key,
            "code": key,
            "location": 0,
            "repeat": False,
            "altKey": False,
            "ctrlKey": False,
            "metaKey": False,
            "shiftKey": False,
        },
    )


async def test_idle_shows_the_agenda_with_the_date_and_time(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    agenda = (
        meeting("Sprint planning", "10:30", "11:00"),
        block("Deep work", "11:00", "12:30"),
    )
    await publish_state(bridge, idle(clock, agenda=agenda))

    await user.should_see("Monday, Jan 5")
    await user.should_see("10:04")
    await user.should_see("Sprint planning")
    await user.should_see("10:30 \u2013 11:00 · meeting")
    await user.should_see("Deep work")
    await user.should_see("11:00 \u2013 12:30")


async def test_a_scheduled_task_on_the_agenda_has_its_own_look(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    agenda = (
        meeting("Sprint planning", "10:30", "11:00"),
        block("Deep work", "11:00", "12:00"),
        AgendaItem(AgendaKind.TIME_BLOCK, "Docs", "13:30", "13:55", task_id="Tasks/Docs.md"),
    )
    await publish_state(bridge, idle(clock, agenda=agenda))

    await user.should_see("13:30 \u2013 13:55 · task")
    looks = [user.find(marker=f"slot-{index}").elements.pop().classes for index in range(3)]
    assert [look[-1] for look in looks] == ["meeting", "block", "task"]
    await user.should_see(marker="legend-task")


async def test_the_now_line_marks_the_time_on_the_agenda(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, idle(clock, agenda=(block("Email", "09:00", "09:30"),)))

    await user.should_see("09:00")
    await user.should_see("13:00")
    await user.should_see(marker="now-line")


async def test_no_now_line_before_the_agenda_starts(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, idle(clock, agenda=(meeting("Review", "11:00", "11:30"),)))

    await user.should_see("11:00 \u2013 11:30 · meeting")
    await user.should_not_see(marker="now-line")


async def test_entries_and_now_past_the_timeline_are_left_off(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    agenda = (block("Early start", "05:00", "05:30"), block("Too late", "09:30", "10:00"))
    await publish_state(bridge, idle(clock, agenda=agenda))

    await user.should_see("Early start")
    await user.should_not_see("Too late")
    await user.should_not_see(marker="now-line")


async def test_an_empty_agenda_starts_at_the_current_hour(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, idle(clock))

    await user.should_see("10:00")
    await user.should_see("14:00")
    await user.should_see(marker="now-line")


async def test_the_agenda_shows_five_valid_entries_at_most(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    agenda = (
        block("Backwards", "10:30", "10:00"),
        *(block(f"Block {n}", f"1{n}:00", f"1{n}:30") for n in range(6)),
    )
    await publish_state(bridge, idle(clock, agenda=agenda))

    await user.should_see("Block 4")
    await user.should_not_see("Block 5")
    await user.should_not_see("Backwards")


async def test_the_clock_runs_without_messages(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, idle(clock))

    await clock.advance(60)

    await user.should_see("10:05")


async def test_clicking_a_task_starts_a_pomodoro_on_it(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, idle(clock, tasks=TASKS))

    user.find(marker="forward").click()
    await user.should_see("Today's tasks")
    await user.should_see("Clear inbox")
    user.find(marker="task-2").click()
    await settle()

    [command] = commands(broker)
    assert command.command is CommandName.START_POMODORO
    assert command.task_id == "tasks/inbox.md"
    assert command.sent_at == clock.now()


async def test_a_task_that_left_the_list_before_the_click_landed_starts_nothing(
    user: User,
    bridge: FakeMqttClient,
    broker: InMemoryBroker,
    clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
):
    await publish_state(bridge, idle(clock, tasks=TASKS))
    user.find(marker="forward").click()
    row = user.find(marker="task-2")  # what the user's finger is on

    await publish_state(bridge, idle(clock, tasks=TASKS[:1]))
    row.click()
    await settle()

    assert commands(broker) == []
    assert "Error" not in caplog.text
    await user.should_see("Write the report")


async def test_the_task_list_shows_five_tasks_at_most(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    tasks = tuple(TaskRef(f"tasks/{n}.md", f"Task {n}") for n in range(1, 7))
    await publish_state(bridge, idle(clock, tasks=tasks))

    user.find(marker="forward").click()

    await user.should_see("Task 5")
    await user.should_not_see("Task 6")
    await user.should_not_see(marker="task-6")


async def test_the_footer_moves_between_the_idle_pages(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, idle(clock, tasks=TASKS))

    user.find(marker="forward").click()
    user.find(marker="forward").click()
    await user.should_see("Low Light")
    await user.should_not_see(marker="forward")

    user.find(marker="back").click()
    await user.should_see("Write the report")
    user.find(marker="back").click()
    await user.should_see(marker="now-line")
    await user.should_not_see(marker="back")


async def test_arrow_keys_move_between_the_idle_pages(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, idle(clock, tasks=TASKS))

    press(user, "ArrowRight")
    await user.should_see("Write the report")
    press(user, "ArrowRight")
    press(user, "ArrowRight")
    await user.should_see("Low Light")

    press(user, "ArrowLeft")
    await user.should_see("Clear inbox")
    press(user, "ArrowLeft")
    press(user, "ArrowLeft")
    await user.should_see("Monday, Jan 5")


async def test_other_keys_and_key_releases_do_nothing(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, idle(clock, tasks=TASKS))

    press(user, "ArrowRight", action="keyup")
    press(user, "Enter")

    await user.should_see("Monday, Jan 5")
    await user.should_not_see("Today's tasks")


async def test_the_chosen_idle_page_stays_while_states_arrive(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, idle(clock, tasks=TASKS))
    press(user, "ArrowRight")

    await publish_state(bridge, idle(clock, tasks=TASKS[:1]))

    await user.should_see("Write the report")
    await user.should_not_see("Clear inbox")


async def test_idle_starts_on_the_agenda_each_time(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, idle(clock, tasks=TASKS))
    press(user, "ArrowRight")
    await publish_state(bridge, focus(clock))

    await publish_state(bridge, idle(clock, tasks=TASKS))

    await user.should_see("Monday, Jan 5")
    await user.should_not_see("Today's tasks")


async def test_now_playing_shows_sample_playback(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, idle(clock))
    press(user, "ArrowRight")
    press(user, "ArrowRight")

    await user.should_see("Low Light")
    await user.should_see("The Night Shift")
    await user.should_see("Desk speakers")
    [play] = user.find(marker="play").elements
    assert play.props["icon"] == "pause"

    user.find(marker="play").click()

    assert play.props["icon"] == "play_arrow"


async def test_tasks_cannot_be_started_unless_the_link_is_live(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, idle(clock, tasks=TASKS))
    user.find(marker="forward").click()
    await user.should_see("Clear inbox")

    await bridge_status(bridge, "offline")

    await user.should_see("Bridge offline")
    await user.should_not_see("Clear inbox")
    assert commands(broker) == []


async def test_the_disconnected_clock_leads_to_now_playing_and_back(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    user.find(marker="now-playing").click()
    await user.should_see("Low Light")

    press(user, "ArrowLeft")
    await user.should_not_see("Low Light")
    await user.should_see("This screen updates as soon as the Bridge is back.")

    press(user, "ArrowRight")
    await publish_state(bridge, idle(clock))
    await user.should_see("Tasks \u203a")
    await user.should_not_see("Low Light")


async def test_now_playing_names_the_page_its_back_link_returns_to(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    user.find(marker="now-playing").click()
    await user.should_see("\u2039 Clock")
    await user.should_not_see("\u2039 Tasks")
    user.find(marker="back").click()
    await user.should_see("This screen updates as soon as the Bridge is back.")

    await publish_state(bridge, idle(clock))
    press(user, "ArrowRight")
    press(user, "ArrowRight")
    await user.should_see("\u2039 Tasks")
    await user.should_not_see("\u2039 Clock")
