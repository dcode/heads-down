"""The display rules in plain Python: from the last State and the time to what is on screen.

Nothing here knows about NiceGUI or MQTT. `Display` keeps what the Bridge last said, and
`Display.screen` turns it into a `Screen`, a plain value the window draws. Each Mode gets a
`Page`; a Mode that has no Page of its own yet shows its name on the placeholder Page.
"""

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from heads_down.contract import CommandName, Mode, State, TaskRef, Timer, TimerStatus

if TYPE_CHECKING:
    from datetime import datetime


class Page(StrEnum):
    """What fills the window."""

    WAITING = "waiting"
    """No State has arrived yet."""
    FOCUS = "focus"
    """A Pomodoro: the countdown, the Task and Pause or Resume."""
    PLACEHOLDER = "placeholder"
    """A Mode this app does not draw yet; its name is shown."""


@dataclass(frozen=True, slots=True)
class Screen:
    """Everything the window shows at one moment.

    Attributes:
        page: Which Page is up.
        mode: The Mode's name, for the placeholder Page.
        countdown: Time left as `m:ss`, minutes growing past 59.
        task: The current Task's title.
        control: The Command the focus Page's button sends (`pause` or `resume`).
    """

    page: Page
    mode: str = ""
    countdown: str = ""
    task: str = ""
    control: CommandName | None = None


def clock_text(seconds: int) -> str:
    """Format seconds as `m:ss`, never below `0:00`."""
    minutes, rest = divmod(max(0, seconds), 60)
    return f"{minutes}:{rest:02d}"


def seconds_left(timer: Timer, now: datetime) -> int:
    """Return a countdown's whole seconds to go: counted from `ends_at`, or held while paused."""
    if timer.ends_at is None:
        return timer.remaining_s or 0
    return max(0, math.ceil((timer.ends_at - now).total_seconds()))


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
            case _:
                return Screen(Page.PLACEHOLDER, mode=state.mode.value)
