"""The display rules in plain Python: from the last State and the time to what is on screen.

Nothing here knows about NiceGUI or MQTT. `Display` keeps what the Bridge last said, and
`Display.screen` turns it into a `Screen`, a plain value the window draws. Each Mode gets a
`Page`; a Mode that has no Page of its own yet shows its name on the placeholder Page.

Idle has three Pages: the agenda, today's Tasks and now playing. Which one is up is the user's
choice; it starts on the agenda each time idle begins and stays put while States arrive.
"""

import math
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from heads_down.contract import (
    AgendaItem,
    AgendaKind,
    CommandName,
    MeetingRef,
    Mode,
    State,
    TaskRef,
    Timer,
    TimerStatus,
)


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
    date: str = ""
    time: str = ""
    hours: tuple[str, ...] = ()
    slots: tuple[Slot, ...] = ()
    now_y: int | None = None
    tasks: tuple[TaskRef, ...] = ()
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


def minute_of_day(text: str) -> int:
    """Return the minutes since midnight of an `HH:MM` time."""
    hours, mins = text.split(":")
    return int(hours) * 60 + int(mins)


def timeline_y(minute: int, base_hour: int) -> int:
    """Return where a minute of the day falls on the agenda that starts at `base_hour`."""
    return TIMELINE_TOP + (minute - base_hour * 60) * HOUR_PX // 60


def place(item: AgendaItem, base_hour: int) -> Slot:
    """Place an agenda entry on the timeline that starts at `base_hour`."""
    start, end = minute_of_day(item.start), minute_of_day(item.end)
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
    items = [i for i in state.agenda if minute_of_day(i.end) >= minute_of_day(i.start)][:MAX_ROWS]
    base = min((minute_of_day(i.start) for i in items), default=now_minute) // 60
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
        return self._mode_screen(state, now)

    def _mode_screen(self, state: State, now: datetime) -> Screen:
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
