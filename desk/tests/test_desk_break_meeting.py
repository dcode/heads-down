"""Break, meeting-soon and after-meeting: what they show and the Commands they send."""

import time
from collections.abc import Iterator
from datetime import timedelta
from typing import TYPE_CHECKING

import pytest
from desk_harness import advance_live, bridge_status, commands, focus, publish_state, settle
from nicegui import ui

from heads_down.contract import (
    CommandName,
    MeetingRef,
    Mode,
    State,
    TaskRef,
    Timer,
    TimerKind,
    TimerStatus,
)

if TYPE_CHECKING:
    from harness import FakeClock, FakeMqttClient, InMemoryBroker
    from nicegui.testing.user import User


def rest(
    clock: FakeClock,
    *,
    left_s: int = 300,
    next_task: TaskRef | None = None,
    skip_allowed: bool = False,
) -> State:
    """A break State with `left_s` to go."""
    timer = Timer(
        TimerKind.BREAK, TimerStatus.RUNNING, 300, ends_at=clock.now() + timedelta(seconds=left_s)
    )
    return State(
        Mode.BREAK, clock.now(), timer=timer, task=next_task, skip_break_allowed=skip_allowed
    )


@pytest.fixture(autouse=True)
def utc_wall_clock(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run with local time equal to UTC, so wall-clock times here are known literals."""
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def meeting(clock: FakeClock, *, in_s: int = 300, title: str = "Sprint planning") -> MeetingRef:
    """A 30-minute Meeting starting `in_s` from now, in local wall-clock time."""
    start = clock.now().astimezone() + timedelta(seconds=in_s)
    end = start + timedelta(minutes=30)
    fmt = "%Y-%m-%dT%H:%M"
    return MeetingRef(title, start.strftime(fmt), end.strftime(fmt))


def meeting_soon(clock: FakeClock, *, carrying: State | None = None) -> State:
    """A meeting-soon State five minutes ahead, carrying the Pomodoro of a focus State."""
    return State(
        Mode.MEETING_SOON,
        clock.now(),
        timer=carrying.timer if carrying else None,
        task=carrying.task if carrying else None,
        meeting=meeting(clock),
    )


async def test_break_shows_its_countdown_and_the_next_task(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(
        bridge, rest(clock, left_s=300, next_task=TaskRef("tasks/plan.md", "Plan the week"))
    )

    await clock.advance(61)

    await user.should_see("3:59")
    await user.should_see("BREAK")
    await user.should_see("Plan the week")


async def test_break_without_a_next_task_shows_no_up_next(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, rest(clock))

    await user.should_see("BREAK")
    await user.should_not_see("UP NEXT")


async def test_skip_break_is_hidden_unless_the_bridge_allows_it(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, rest(clock, skip_allowed=False))

    await user.should_see("BREAK")
    await user.should_not_see("Skip break")


async def test_skip_break_sends_skip_break_when_allowed(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, rest(clock, skip_allowed=True))

    user.find("Skip break").click()
    await settle()

    [command] = commands(broker)
    assert command.command is CommandName.SKIP_BREAK
    assert command.sent_at == clock.now()


async def test_meeting_soon_shows_the_meeting_and_counts_down_to_it(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, meeting_soon(clock))

    await advance_live(bridge, clock, 61)

    await user.should_see("MEETING SOON")
    await user.should_see("Sprint planning")
    await user.should_see("09:05 \N{EN DASH} 09:35")
    await user.should_see("3:59")


async def test_meeting_countdown_stops_at_zero(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, meeting_soon(clock))

    await advance_live(bridge, clock, 400)

    await user.should_see("0:00")


async def test_meeting_soon_carries_a_running_pomodoro_and_offers_to_pause_it(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(
        bridge, meeting_soon(clock, carrying=focus(clock, left_s=1500, title="Write the report"))
    )

    await advance_live(bridge, clock, 60)

    await user.should_see("Pomodoro running: Write the report")
    await user.should_see("· 24:00 left")
    user.find("Pause for meeting").click()
    await settle()
    assert [c.command for c in commands(broker)] == [CommandName.PAUSE]


async def test_pause_for_meeting_is_hidden_unless_the_link_is_live(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, meeting_soon(clock, carrying=focus(clock, left_s=1500)))

    await clock.advance(31)

    await user.should_see("Bridge not responding")
    await user.should_see("Not now")
    await user.should_not_see("Pause for meeting")


async def test_meeting_soon_with_a_paused_pomodoro_offers_no_pause(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(
        bridge,
        meeting_soon(clock, carrying=focus(clock, left_s=754, paused=True, title="Report")),
    )

    await user.should_see("Pomodoro paused: Report")
    await user.should_see("· 12:34 left")
    await user.should_not_see("Pause for meeting")


async def test_not_now_dismisses_the_break_in(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(bridge, meeting_soon(clock))

    await user.should_not_see("Pause for meeting")
    await user.should_not_see(marker="carried")
    user.find("Not now").click()
    await settle()

    assert [c.command for c in commands(broker)] == [CommandName.NOT_NOW]


async def test_meeting_soon_names_a_carried_pomodoro_even_without_its_task(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    carried = focus(clock, left_s=1500)
    await publish_state(
        bridge,
        State(Mode.MEETING_SOON, clock.now(), timer=carried.timer, meeting=meeting(clock)),
    )

    await user.should_see("Pomodoro running")
    await user.should_see("· 25:00 left")


async def test_a_long_task_title_is_shortened_but_the_time_left_is_kept_apart(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    # The title shortens with an ellipsis on one line; the time left is its own label, so it
    # stays whole however long the title is.
    title = "Follow up with the platform team on the appointment docs and the review"
    await publish_state(
        bridge, meeting_soon(clock, carrying=focus(clock, left_s=1301, title=title))
    )

    await user.should_see(f"Pomodoro running: {title}")
    [task] = user.find(marker="carried-task").elements
    [left] = user.find(marker="carried-left").elements
    assert isinstance(task, ui.label)
    assert isinstance(left, ui.label)
    assert (task.text, left.text) == (f"Pomodoro running: {title}", "· 21:41 left")


def after_meeting(clock: FakeClock, *, offer: TaskRef | None = None) -> State:
    """An after-meeting State for a Meeting that just ended, offering `offer`."""
    return State(Mode.AFTER_MEETING, clock.now(), meeting=meeting(clock, in_s=-1800), task=offer)


async def test_after_meeting_offers_a_new_pomodoro_on_the_task(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(
        bridge, after_meeting(clock, offer=TaskRef("tasks/report.md", "Write the report"))
    )

    await user.should_see("Sprint planning ended")
    await user.should_see("Start a new Pomodoro on")
    await user.should_see("Write the report?")
    user.find("Yes, start").click()
    await settle()

    [command] = commands(broker)
    assert command.command is CommandName.START_POMODORO
    assert command.task_id == "tasks/report.md"
    assert command.sent_at == clock.now()


async def test_after_meeting_with_nothing_queued_offers_no_start(
    user: User, bridge: FakeMqttClient, clock: FakeClock
):
    await publish_state(bridge, after_meeting(clock))

    await user.should_see("Nothing queued")
    await user.should_not_see("Start a new Pomodoro on")
    await user.should_not_see("Yes, start")


async def test_declining_the_offer_dismisses_and_the_bridge_returns_to_idle(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(
        bridge, after_meeting(clock, offer=TaskRef("tasks/report.md", "Write the report"))
    )

    user.find("No, show agenda").click()
    await settle()
    assert [c.command for c in commands(broker)] == [CommandName.DISMISS]

    await publish_state(bridge, State(Mode.IDLE, clock.now()))
    await user.should_not_see("No, show agenda")


async def test_after_meeting_offers_no_start_unless_the_link_is_live(
    user: User, bridge: FakeMqttClient, broker: InMemoryBroker, clock: FakeClock
):
    await publish_state(
        bridge, after_meeting(clock, offer=TaskRef("tasks/report.md", "Write the report"))
    )

    await bridge_status(bridge, "offline")

    await user.should_see("Bridge offline")
    await user.should_not_see("Yes, start")
    assert commands(broker) == []
