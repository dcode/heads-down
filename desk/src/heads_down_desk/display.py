"""The display rules in plain Python: from the last State and the time to what is on screen.

Nothing here knows about NiceGUI or MQTT. `Display` keeps what the Bridge last said, and
`Display.screen` turns it into a `Screen`, a plain value the window draws. Each Mode gets a
`Page`; a Mode that has no Page of its own yet shows its name on the placeholder Page.
"""

import math
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from heads_down.contract import CommandName, MeetingRef, Mode, State, TaskRef, Timer, TimerStatus


class Page(StrEnum):
    """What fills the window."""

    WAITING = "waiting"
    """No State has arrived yet."""
    FOCUS = "focus"
    """A Pomodoro: the countdown, the Task and Pause or Resume."""
    PLACEHOLDER = "placeholder"
    """A Mode this app does not draw yet; its name is shown."""
    BREAK = "break"
    """A Break: its countdown, the next Task and, when allowed, Skip break."""
    MEETING_SOON = "meeting-soon"
    """The Break-in before a Meeting: the Meeting, time to it and any Pomodoro carried along."""
    AFTER_MEETING = "after-meeting"
    """After a Meeting: a new Pomodoro on the Task on offer, or back to the agenda."""


@dataclass(frozen=True, slots=True)
class Screen:
    """Everything the window shows at one moment.

    Attributes:
        page: Which Page is up.
        mode: The Mode's name, for the placeholder Page.
        countdown: Time left as `m:ss`, minutes growing past 59.
        task: The current Task's title.
        control: The Command the focus Page's button sends (`pause` or `resume`).
        skip_break: Whether the Break Page offers Skip break.
        meeting: The Meeting's title.
        meeting_time: The Meeting's local start and end, `HH:MM`, joined by an en dash.
        starts_in: Time to the Meeting's start as `m:ss`, never below `0:00`.
        carried: The line about a Pomodoro carried into meeting-soon, empty when there is none.
        pause_for_meeting: Whether meeting-soon offers to pause a running Pomodoro.
        offer: The id of the Task after-meeting offers to start, `None` when nothing is queued.
    """

    page: Page
    mode: str = ""
    countdown: str = ""
    task: str = ""
    control: CommandName | None = None
    skip_break: bool = False
    meeting: str = ""
    meeting_time: str = ""
    starts_in: str = ""
    carried: str = ""
    pause_for_meeting: bool = False
    offer: str | None = None


LOCAL_MINUTE = "%Y-%m-%dT%H:%M"
"""The contract's local wall-clock format for a Meeting's start and end."""


def clock_text(seconds: int) -> str:
    """Format seconds as `m:ss`, never below `0:00`."""
    minutes, rest = divmod(max(0, seconds), 60)
    return f"{minutes}:{rest:02d}"


def seconds_left(timer: Timer, now: datetime) -> int:
    """Return a countdown's whole seconds to go: counted from `ends_at`, or held while paused."""
    if timer.ends_at is None:
        return timer.remaining_s or 0
    return max(0, math.ceil((timer.ends_at - now).total_seconds()))


def meeting_time(meeting: MeetingRef) -> str:
    """Return a Meeting's local start and end, `HH:MM`, joined by an en dash as on the board."""
    return f"{meeting.start[11:]} \N{EN DASH} {meeting.end[11:]}"


def seconds_until(meeting: MeetingRef, now: datetime) -> int:
    """Return whole seconds from `now` to a Meeting's local start, never below zero."""
    start = datetime.strptime(meeting.start, LOCAL_MINUTE).astimezone()
    return max(0, math.ceil((start - now).total_seconds()))


def _carried(timer: Timer | None, task: TaskRef | None, now: datetime) -> str:
    if timer is None:
        return ""
    status = "running" if timer.status is TimerStatus.RUNNING else "paused"
    title = f": {task.title}" if task else ""
    return f"Pomodoro {status}{title} · {clock_text(seconds_left(timer, now))} left"


class Display:
    """Remembers the last State and derives the Screen from it."""

    def __init__(self) -> None:
        """Start with no State, so the waiting Page shows."""
        self._state: State | None = None

    def apply(self, state: State) -> None:
        """Take a State from the Bridge."""
        self._state = state

    def screen(self, now: datetime) -> Screen:
        """Return what to show at `now`."""
        state = self._state
        if state is None:
            return Screen(Page.WAITING)
        match state:
            case State(mode=Mode.FOCUS, timer=Timer() as timer, task=TaskRef() as task):
                running = timer.status is TimerStatus.RUNNING
                return Screen(
                    Page.FOCUS,
                    mode=Mode.FOCUS.value,
                    countdown=clock_text(seconds_left(timer, now)),
                    task=task.title,
                    control=CommandName.PAUSE if running else CommandName.RESUME,
                )
            case State(mode=Mode.BREAK, timer=Timer() as timer):
                return Screen(
                    Page.BREAK,
                    mode=Mode.BREAK.value,
                    countdown=clock_text(seconds_left(timer, now)),
                    task=state.task.title if state.task else "",
                    skip_break=state.skip_break_allowed,
                )
            case State(mode=Mode.MEETING_SOON, meeting=MeetingRef() as meeting, timer=timer):
                return Screen(
                    Page.MEETING_SOON,
                    mode=Mode.MEETING_SOON.value,
                    meeting=meeting.title,
                    meeting_time=meeting_time(meeting),
                    starts_in=clock_text(seconds_until(meeting, now)),
                    carried=_carried(timer, state.task, now),
                    pause_for_meeting=timer is not None and timer.status is TimerStatus.RUNNING,
                )
            case State(mode=Mode.AFTER_MEETING, meeting=MeetingRef() as meeting, task=task):
                return Screen(
                    Page.AFTER_MEETING,
                    mode=Mode.AFTER_MEETING.value,
                    meeting=meeting.title,
                    task=task.title if task else "",
                    offer=task.id if task else None,
                )
            case _:
                return Screen(Page.PLACEHOLDER, mode=state.mode.value)
