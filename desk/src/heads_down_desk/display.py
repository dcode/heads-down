"""The display rules in plain Python: from the last State and the time to what is on screen.

Nothing here knows about NiceGUI or MQTT. `Display` keeps what the Bridge last said, and
`Display.screen` turns it into a `Screen`, a plain value the window draws. Each Mode gets a
`Page`.

`Display` also judges the Link from the app's broker connection, the Bridge status and the last
sign of life, and falls back to the disconnected clock when the Link is not live and nothing is
counting down. The rules are in docs/CONTRACT.md under "Display rules".

It remembers when the countdown in progress really began, across a pause and resume, and says
when a Finished message is due: once per countdown that runs out while the Link is not live.
`Countdown` is what a restart needs to carry that on.

Idle has three Pages: the agenda, today's Tasks and now playing, and disconnected two: the
clock and now playing. Which one is up is the user's choice; it starts on the first each time
its Mode comes on screen and stays put while States arrive.

From the focus and Break Pages the user can look away: the idle Pages show over the running
countdown, with a chip that returns to it, and Task rows start nothing. From the focus Page the
user can ask to stop the Pomodoro, which shows a confirmation. Both end by themselves when the
Mode on screen changes.

An older Bridge sends the agenda and Tasks only when idle, so a focus or Break State that comes
without them keeps the last ones, as the board does.
"""

import math
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum

from heads_down.contract import (
    STALENESS_TIMEOUT_S,
    AgendaItem,
    AgendaKind,
    CommandName,
    Finished,
    MeetingRef,
    Mode,
    State,
    TaskRef,
    Timer,
    TimerKind,
    TimerStatus,
)


class Link(StrEnum):
    """The display's view of the Bridge."""

    LIVE = "live"
    STALE = "stale"
    OFFLINE = "offline"


LINK_TEXT = {
    Link.LIVE: "Waiting for the Bridge",
    Link.STALE: "Bridge not responding",
    Link.OFFLINE: "Bridge offline",
}
"""What the indicator and the disconnected banner say for each Link."""

NEEDS_LIVE = frozenset(
    {
        CommandName.PAUSE,
        CommandName.RESUME,
        CommandName.START_POMODORO,
        CommandName.STOP_POMODORO,
    }
)
"""Commands sent only while the Link is live, so the display and TaskNotes cannot diverge."""


class Overlay(StrEnum):
    """What, if anything, covers the Mode's own Page."""

    NONE = "none"
    """Nothing: the Mode's own Page is up."""
    LOOKING_AWAY = "looking-away"
    """The idle Pages, over the focus or Break countdown."""
    CONFIRMING_STOP = "confirming-stop"
    """The confirmation to stop the Pomodoro, over the focus Page."""


class Page(StrEnum):
    """What fills the window."""

    DISCONNECTED = "disconnected"
    """The clock and the Link banner: the Link is not live and nothing is counting down."""
    FOCUS = "focus"
    """A Pomodoro: the countdown, the Task and Pause or Resume."""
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

OFFLINE_PAGES = (Page.DISCONNECTED, Page.NOW_PLAYING)
"""The disconnected Pages: the clock, then now playing, which needs no Bridge."""

MODE_PAGES = {Mode.IDLE: IDLE_PAGES, Mode.DISCONNECTED: OFFLINE_PAGES}
"""The Modes with more than one Page."""

LOOK_AWAY_MODES = frozenset({Mode.FOCUS, Mode.BREAK})
"""The Modes whose countdown the user can look away from, to the idle Pages."""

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
        time_left: The countdown's time to go as `m:ss`, minutes growing past 59.
        task: The current Task's title.
        control: The Command the focus Page's button sends (`pause` or `resume`).
        link: The Link; the indicator shows whenever it is not live, and Commands in
            `NEEDS_LIVE` are disabled.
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
        back_to: The Page the back link returns to, within the Mode on screen, or `None` on its
            first Page.
        chip: While the user looks away, the timer Page the countdown chip returns to (focus or
            Break), with the countdown in `time_left`; `None` otherwise.
        start_allowed: Whether Task rows start a Pomodoro: the Link is live and the user is not
            looking away from a running one.
        stop_allowed: Whether holding the focus Page's button asks to stop the Pomodoro: the Link
            is live.
        confirm_stop: Whether the confirmation to stop the Pomodoro is up.
    """

    page: Page
    time_left: str = ""
    task: str = ""
    control: CommandName | None = None
    link: Link = Link.LIVE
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
    back_to: Page | None = None
    chip: Page | None = None
    start_allowed: bool = False
    stop_allowed: bool = False
    confirm_stop: bool = False


@dataclass(frozen=True, slots=True)
class Countdown:
    """The countdown in progress, as much as a restart needs to carry it on and report it.

    Attributes:
        state: The last State, which has the timer.
        started_at: When the countdown really began, kept across a pause and resume.
        finished_for: The `ends_at` a Finished message was last due for, so it is due once.
    """

    state: State
    started_at: datetime
    finished_for: datetime | None = None


CONTINUITY_S = 2
"""How far, in seconds, a State's time to go may differ from the last one's and still carry on
the same countdown: `remaining_s` is rounded to whole seconds."""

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


def local_date_time(now: datetime) -> tuple[str, str]:
    """Return the local date as `Monday, Jan 5` and the local time as `HH:MM`, as on the board."""
    local = now.astimezone()
    return f"{local:%A, %b} {local.day}", f"{local:%H:%M}"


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
    date, time = local_date_time(now)
    now_minute = local.hour * 60 + local.minute
    items = [i for i in state.agenda if minute_of_day(i.end) >= minute_of_day(i.start)][:MAX_ROWS]
    base = min((minute_of_day(i.start) for i in items), default=now_minute) // 60
    now_y = timeline_y(now_minute, base)
    return Screen(
        page,
        date=date,
        time=time,
        hours=tuple(f"{(base + n) % 24:02d}:00" for n in range(TIMELINE_HOURS)),
        slots=tuple(s for s in (place(i, base) for i in items) if s.top < SLOT_LIMIT),
        now_y=now_y if now_minute >= base * 60 and now_y < NOW_LIMIT else None,
        tasks=state.tasks[:MAX_ROWS],
    )


def local_minute(text: str) -> datetime:
    """Return a Meeting's local `YYYY-MM-DDTHH:MM` as an aware time in the machine's zone."""
    return datetime.strptime(text, LOCAL_MINUTE).astimezone()


def meeting_time(meeting: MeetingRef) -> str:
    """Return a Meeting's local start and end, `HH:MM`, joined by an en dash as on the board."""
    start, end = local_minute(meeting.start), local_minute(meeting.end)
    return f"{start:%H:%M} \N{EN DASH} {end:%H:%M}"


def seconds_until(meeting: MeetingRef, now: datetime) -> int:
    """Return whole seconds from `now` to a Meeting's local start, never below zero."""
    start = local_minute(meeting.start)
    return max(0, math.ceil((start - now).total_seconds()))


def _carried(timer: Timer | None, task: TaskRef | None, now: datetime) -> str:
    if timer is None:
        return ""
    status = "running" if timer.status is TimerStatus.RUNNING else "paused"
    title = f": {task.title}" if task else ""
    return f"Pomodoro {status}{title} · {clock_text(seconds_left(timer, now))} left"


def _left_at(timer: Timer, at: datetime) -> float:
    """Return the seconds a countdown has to go at `at`: held while paused, else to `ends_at`."""
    if timer.ends_at is None:
        return timer.remaining_s or 0
    return (timer.ends_at - at).total_seconds()


def _same_countdown(before: State | None, after: State) -> bool:
    """Whether `after` carries on `before`'s countdown, through any pause or resume.

    It must have the same kind, Task and length, and, as of `after`'s `sent_at`, as much time to
    go as `before`'s would have had: a new countdown of the same length does not.
    """
    old, new = (None if before is None else before.timer), after.timer
    return (
        before is not None
        and old is not None
        and new is not None
        and old.kind is new.kind
        and old.duration_s == new.duration_s
        and (before.task and before.task.id) == (after.task and after.task.id)
        and abs(_left_at(old, after.sent_at) - _left_at(new, after.sent_at)) <= CONTINUITY_S
    )


def _started_at(
    before: State | None, started_at: datetime | None, after: State, now: datetime
) -> datetime | None:
    """Return when the countdown in `after` really began, kept across a pause and resume."""
    timer = after.timer
    if timer is None:
        return None
    if started_at is not None and _same_countdown(before, after):
        return started_at
    if timer.ends_at is not None:
        return timer.ends_at - timedelta(seconds=timer.duration_s)
    return now - timedelta(seconds=timer.duration_s - (timer.remaining_s or 0))


def _keep_lists(before: State | None, after: State) -> State:
    """Return `after`, keeping `before`'s agenda or Tasks where a focus or Break State has none.

    An older Bridge sends them only when idle; this keeps looking away useful with it.
    """
    if before is None or after.mode not in LOOK_AWAY_MODES:
        return after
    return replace(after, agenda=after.agenda or before.agenda, tasks=after.tasks or before.tasks)


def _chip_text(state: State, screen: Screen) -> str:
    """Return the countdown chip's text: the time left, then ` paused` for a paused Pomodoro."""
    paused = state.timer is not None and state.timer.status is TimerStatus.PAUSED
    return f"{screen.time_left} paused" if paused else screen.time_left


class Display:
    """Remembers the last State and the Link's inputs, and derives the Screen from them."""

    def __init__(self, timeout_s: float = STALENESS_TIMEOUT_S) -> None:
        """Start with no State and no broker connection, so the Link is offline.

        Args:
            timeout_s: The staleness timeout: with nothing heard for longer, the Link is stale.
        """
        self._timeout = timedelta(seconds=timeout_s)
        self._state: State | None = None
        self._fresh = False
        self._broker_up = False
        self._bridge_online = True
        self._heard_at: datetime | None = None
        self._shown_mode: Mode | None = None
        self._choice = 0
        self._overlay = Overlay.NONE
        self._started_at: datetime | None = None
        self._finished_for: datetime | None = None

    def link(self, now: datetime) -> Link:
        """Return the Link at `now`."""
        if not self._broker_up or not self._bridge_online or self._heard_at is None:
            return Link.OFFLINE
        return Link.STALE if now - self._heard_at > self._timeout else Link.LIVE

    def connected(self, now: datetime) -> None:
        """The app's broker connection is up; the Link waits for a new sign of life."""
        self._judge(now)
        self._broker_up = True
        self._heard_at = None

    def lost(self, now: datetime) -> None:
        """The app's broker connection is down."""
        self._broker_up = False
        self._judge(now)

    def bridge_status(self, *, online: bool, now: datetime) -> None:
        """Take the retained Bridge status; coming back online waits for a new sign of life."""
        self._judge(now)
        if online and not self._bridge_online:
            self._heard_at = None
        self._bridge_online = online
        self._judge(now)

    def heard(self, at: datetime, now: datetime) -> None:
        """Note a sign of life from the Bridge sent at `at` (a heartbeat's arrival)."""
        self._judge(now)
        at = min(at, now)
        self._heard_at = at if self._heard_at is None else max(self._heard_at, at)

    def apply(self, state: State, now: datetime) -> None:
        """Take a State from the Bridge, heard as of its `sent_at`."""
        self.heard(state.sent_at, now)
        self._started_at = _started_at(self._state, self._started_at, state, now)
        self._state = _keep_lists(self._state, state)
        self._fresh = self.link(now) is Link.LIVE

    @property
    def countdown(self) -> Countdown | None:
        """The countdown in progress, or None when the last State had no timer."""
        if self._state is None or self._started_at is None:
            return None
        return Countdown(self._state, self._started_at, self._finished_for)

    def restore(self, countdown: Countdown) -> None:
        """Carry on a countdown saved by an earlier run; its State is not fresh."""
        self._state = countdown.state
        self._started_at = countdown.started_at
        self._finished_for = countdown.finished_for

    def take_finished(self, now: datetime) -> Finished | None:
        """Return the Finished message due at `now` and mark it sent, so it is due only once.

        One is due when the State's running timer has run out while the Link is not live.
        """
        countdown = self.countdown
        timer = None if countdown is None else countdown.state.timer
        if (
            countdown is None
            or timer is None
            or timer.ends_at is None
            or timer.ends_at > now
            or timer.ends_at == countdown.finished_for
            or self.link(now) is Link.LIVE
        ):
            return None
        self._finished_for = timer.ends_at
        task = countdown.state.task
        task_id = task.id if timer.kind is TimerKind.POMODORO and task is not None else None
        return Finished(timer.kind, countdown.started_at, timer.ends_at, task_id)

    def _judge(self, now: datetime) -> None:
        """Forget that the State is fresh once the Link is not live."""
        if self.link(now) is not Link.LIVE:
            self._fresh = False

    def _pages(self) -> tuple[Page, ...]:
        """Return the Pages the user moves through: the idle Pages while looking away."""
        if self._overlay is Overlay.LOOKING_AWAY:
            return IDLE_PAGES
        return MODE_PAGES.get(self._shown_mode, ())

    def turn(self, step: int) -> None:
        """Move `step` Pages forward (or back, when negative) within the Mode on screen.

        Only idle and disconnected have more than one Page, and focus and Break while the user
        looks away; the move stops at either end.
        """
        last = max(0, len(self._pages()) - 1)
        self._choice = max(0, min(last, self._choice + step))

    def look_away(self) -> None:
        """Show the idle Pages over the countdown, from the focus or Break Page only.

        It starts on the agenda and lasts until `look_back` or until the Mode on screen changes.
        """
        if self._shown_mode in LOOK_AWAY_MODES and self._overlay is Overlay.NONE:
            self._overlay = Overlay.LOOKING_AWAY
            self._choice = 0

    def look_back(self) -> None:
        """Return from looking away to the countdown's own Page."""
        if self._overlay is Overlay.LOOKING_AWAY:
            self._overlay = Overlay.NONE
            self._choice = 0

    def ask_stop(self, now: datetime) -> None:
        """Show the confirmation to stop the Pomodoro, from the focus Page while the Link is live.

        It closes on `keep_going` or by itself when the Mode on screen changes.
        """
        if (
            self._shown_mode is Mode.FOCUS
            and self._overlay is Overlay.NONE
            and self.link(now) is Link.LIVE
        ):
            self._overlay = Overlay.CONFIRMING_STOP

    def keep_going(self) -> None:
        """Close the confirmation to stop the Pomodoro."""
        if self._overlay is Overlay.CONFIRMING_STOP:
            self._overlay = Overlay.NONE

    def close_overlay(self) -> None:
        """Close whatever covers the Mode's own Page: the confirmation to stop, or looking away."""
        self.keep_going()
        self.look_back()

    def screen(self, now: datetime) -> Screen:
        """Return what to show at `now`."""
        self._judge(now)
        link = self.link(now)
        page = self._page(now, link)
        pages = self._pages()
        live = link is Link.LIVE
        return replace(
            page,
            link=link,
            back_to=pages[self._choice - 1] if self._choice > 0 else None,
            start_allowed=live and page.chip is None,
            stop_allowed=live and page.page is Page.FOCUS,
            confirm_stop=self._overlay is Overlay.CONFIRMING_STOP,
        )

    def _shows_state(self, state: State, now: datetime, link: Link) -> bool:
        """Whether the State's own Page is up, rather than the disconnected clock."""
        ends_at = None if state.timer is None else state.timer.ends_at  # None unless running
        if ends_at is not None and ends_at > now:
            return True  # a running countdown is never interrupted by a Link loss
        expired = ends_at is not None
        return link is Link.LIVE and (self._fresh or not expired)

    def _page(self, now: datetime, link: Link) -> Screen:
        state = self._state
        shows = state is not None and self._shows_state(state, now, link)
        mode = state.mode if state is not None and shows else Mode.DISCONNECTED
        if mode is not self._shown_mode:
            self._shown_mode = mode
            self._choice = 0  # a Mode starts on its first Page each time it comes on screen
            self._overlay = Overlay.NONE  # a Mode change returns to its own Page
        if state is None or mode is Mode.DISCONNECTED:
            if OFFLINE_PAGES[self._choice] is Page.NOW_PLAYING:
                return Screen(Page.NOW_PLAYING)
            date, time = local_date_time(now)
            return Screen(Page.DISCONNECTED, date=date, time=time)
        screen = self._mode_screen(state, now, link)
        if self._overlay is Overlay.LOOKING_AWAY:
            idle = agenda_screen(state, IDLE_PAGES[self._choice], now)
            return replace(idle, time_left=_chip_text(state, screen), chip=screen.page)
        return screen

    def _mode_screen(self, state: State, now: datetime, link: Link) -> Screen:
        match state:
            case State(mode=Mode.FOCUS, timer=Timer() as timer, task=TaskRef() as task):
                running = timer.status is TimerStatus.RUNNING
                return Screen(
                    Page.FOCUS,
                    time_left=clock_text(seconds_left(timer, now)),
                    task=task.title,
                    control=CommandName.PAUSE if running else CommandName.RESUME,
                )
            case State(mode=Mode.BREAK, timer=Timer() as timer):
                return Screen(
                    Page.BREAK,
                    time_left=clock_text(seconds_left(timer, now)),
                    task=state.task.title if state.task else "",
                    skip_break=state.skip_break_allowed,
                )
            case State(mode=Mode.MEETING_SOON, meeting=MeetingRef() as meeting, timer=timer):
                return Screen(
                    Page.MEETING_SOON,
                    meeting=meeting.title,
                    meeting_time=meeting_time(meeting),
                    starts_in=clock_text(seconds_until(meeting, now)),
                    carried=_carried(timer, state.task, now),
                    pause_for_meeting=link is Link.LIVE
                    and timer is not None
                    and timer.status is TimerStatus.RUNNING,
                )
            case State(mode=Mode.AFTER_MEETING, meeting=MeetingRef() as meeting, task=task):
                return Screen(
                    Page.AFTER_MEETING,
                    meeting=meeting.title,
                    task=task.title if task else "",
                    offer=task.id if task else None,
                )
            case _:  # idle; a disconnected State never gets here
                return agenda_screen(state, IDLE_PAGES[self._choice], now)
