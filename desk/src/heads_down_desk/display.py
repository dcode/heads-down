"""The display rules in plain Python: from the last State and the time to what is on screen.

Nothing here knows about NiceGUI or MQTT. `Display` keeps what the Bridge last said, and
`Display.screen` turns it into a `Screen`, a plain value the window draws. Each Mode gets a
`Page`; a Mode that has no Page of its own yet shows its name on the placeholder Page.

Idle has three Pages: the agenda, today's Tasks and now playing. Which one is up is the user's
choice; it starts on the agenda each time idle begins and stays put while States arrive.
"""

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from heads_down.contract import (
    AgendaItem,
    AgendaKind,
    CommandName,
    Mode,
    State,
    TaskRef,
    Timer,
    TimerStatus,
)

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
    AGENDA = "agenda"
    """Idle: today's Meetings and Time blocks on a timeline, with a now line."""
    TASKS = "tasks"
    """Idle: today's Tasks; choosing one starts a Pomodoro."""
    NOW_PLAYING = "now-playing"
    """Idle: what the speakers play (sample data for now)."""


IDLE_PAGES = (Page.AGENDA, Page.TASKS, Page.NOW_PLAYING)
"""The idle Pages in the order the user moves through them."""

MAX_ROWS = 5
"""At most this many agenda entries and Tasks are shown, as on the board."""

TIMELINE_TOP = 92
"""Where the agenda's first hour starts, in canvas pixels."""
HOUR_PX = 104
"""Height of one hour on the agenda."""
TIMELINE_HOURS = 5
"""How many hours the agenda shows, starting at the hour of its earliest entry."""
SLOT_LIMIT = 520
"""An agenda entry starting at or below this line is off the timeline."""
NOW_LIMIT = 506
"""The now line is drawn only above this line."""


@dataclass(frozen=True, slots=True)
class Slot:
    """An agenda entry placed on the timeline.

    Attributes:
        title: What it is.
        span: Its start and end, joined by an en dash, then ` · meeting` for a Meeting.
        meeting: Whether it is a Meeting rather than a Time block.
        top: Its top edge on the canvas, in pixels.
        height: Its height in pixels, never shorter than one line.
    """

    title: str
    span: str
    meeting: bool
    top: int
    height: int


@dataclass(frozen=True, slots=True)
class Screen:
    """Everything the window shows at one moment.

    Attributes:
        page: Which Page is up.
        mode: The Mode's name, for the placeholder Page.
        countdown: Time left as `m:ss`, minutes growing past 59.
        task: The current Task's title.
        control: The Command the focus Page's button sends (`pause` or `resume`).
        date: Today's local date, as `Monday, Jan 5`.
        time: The local time, as `HH:MM`.
        hours: The agenda's hour labels, top to bottom.
        slots: The agenda entries on the timeline.
        now_y: Where the agenda's now line goes, or `None` when now is off the timeline.
        tasks: Today's Tasks, any one of which can be started.
    """

    page: Page
    mode: str = ""
    countdown: str = ""
    task: str = ""
    control: CommandName | None = None
    date: str = ""
    time: str = ""
    hours: tuple[str, ...] = ()
    slots: tuple[Slot, ...] = ()
    now_y: int | None = None
    tasks: tuple[TaskRef, ...] = ()


def clock_text(seconds: int) -> str:
    """Format seconds as `m:ss`, never below `0:00`."""
    minutes, rest = divmod(max(0, seconds), 60)
    return f"{minutes}:{rest:02d}"


def seconds_left(timer: Timer, now: datetime) -> int:
    """Return a countdown's whole seconds to go: counted from `ends_at`, or held while paused."""
    if timer.ends_at is None:
        return timer.remaining_s or 0
    return max(0, math.ceil((timer.ends_at - now).total_seconds()))


def minutes(text: str) -> int:
    """Return the minutes since midnight of an `HH:MM` time."""
    hours, mins = text.split(":")
    return int(hours) * 60 + int(mins)


def timeline_y(minute: int, base_hour: int) -> int:
    """Return where a minute of the day falls on the agenda that starts at `base_hour`."""
    return TIMELINE_TOP + (minute - base_hour * 60) * HOUR_PX // 60


def place(item: AgendaItem, base_hour: int) -> Slot:
    """Place an agenda entry on the timeline that starts at `base_hour`."""
    start, end = minutes(item.start), minutes(item.end)
    meeting = item.kind is AgendaKind.MEETING
    return Slot(
        title=item.title,
        span=f"{item.start} \u2013 {item.end}" + (" · meeting" if meeting else ""),
        meeting=meeting,
        top=timeline_y(start, base_hour),
        height=max(48, (end - start) * HOUR_PX // 60 - 4),
    )


def agenda_screen(state: State, page: Page, now: datetime) -> Screen:
    """Return an idle Screen: the agenda timeline and Tasks as of the local time at `now`."""
    local = now.astimezone()
    now_minute = local.hour * 60 + local.minute
    items = [i for i in state.agenda if minutes(i.end) >= minutes(i.start)][:MAX_ROWS]
    base = min((minutes(i.start) for i in items), default=now_minute) // 60
    now_y = timeline_y(now_minute, base)
    return Screen(
        page,
        mode=Mode.IDLE.value,
        date=f"{local:%A, %b} {local.day}",
        time=f"{local:%H:%M}",
        hours=tuple(f"{(base + n) % 24:02d}:00" for n in range(TIMELINE_HOURS)),
        slots=tuple(s for s in (place(i, base) for i in items) if s.top < SLOT_LIMIT),
        now_y=now_y if now_minute >= base * 60 and now_y < NOW_LIMIT else None,
        tasks=state.tasks[:MAX_ROWS],
    )


class Display:
    """Remembers the last State and derives the Screen from it."""

    def __init__(self) -> None:
        """Start with no State, so the waiting Page shows."""
        self._state: State | None = None
        self._idle_page = Page.AGENDA

    def apply(self, state: State) -> None:
        """Take a State from the Bridge; idle begins on the agenda."""
        if state.mode is Mode.IDLE and (self._state is None or self._state.mode is not Mode.IDLE):
            self._idle_page = Page.AGENDA
        self._state = state

    def turn(self, step: int) -> None:
        """Move `step` idle Pages forward (or back, when negative), stopping at either end."""
        index = IDLE_PAGES.index(self._idle_page) + step
        self._idle_page = IDLE_PAGES[max(0, min(len(IDLE_PAGES) - 1, index))]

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
            case State(mode=Mode.IDLE):
                return agenda_screen(state, self._idle_page, now)
            case _:
                return Screen(Page.PLACEHOLDER, mode=state.mode.value)
