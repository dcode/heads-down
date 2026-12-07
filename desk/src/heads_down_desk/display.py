"""The display rules in plain Python: from the last State and the time to what is on screen.

Nothing here knows about NiceGUI or MQTT. `Display` keeps what the Bridge last said, and
`Display.screen` turns it into a `Screen`, a plain value the window draws. Each Mode gets a
`Page`; a Mode that has no Page of its own yet shows its name on the placeholder Page.

`Display` also judges the Link from the app's broker connection, the Bridge status and the last
sign of life, and falls back to the disconnected clock when the Link is not live and nothing is
counting down. The rules are in docs/CONTRACT.md under "Display rules".
"""

import math
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum

from heads_down.contract import (
    STALENESS_TIMEOUT_S,
    CommandName,
    MeetingRef,
    Mode,
    State,
    TaskRef,
    Timer,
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

NEEDS_LIVE = frozenset({CommandName.PAUSE, CommandName.RESUME, CommandName.START_POMODORO})
"""Commands sent only while the Link is live, so the display and TaskNotes cannot diverge."""


class Page(StrEnum):
    """What fills the window."""

    DISCONNECTED = "disconnected"
    """The clock and the Link banner: the Link is not live and nothing is counting down."""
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
        link: The Link; the indicator shows whenever it is not live, and Commands in
            `NEEDS_LIVE` are disabled.
        clock: Local time as `HH:MM`, for the disconnected Page.
        date: Local date such as `Monday, Jan 5`, for the disconnected Page.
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
    link: Link = Link.LIVE
    clock: str = ""
    date: str = ""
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
        self._state = state
        self._fresh = self.link(now) is Link.LIVE

    def _judge(self, now: datetime) -> None:
        """Forget that the State is fresh once the Link is not live."""
        if self.link(now) is not Link.LIVE:
            self._fresh = False

    def screen(self, now: datetime) -> Screen:
        """Return what to show at `now`."""
        self._judge(now)
        link = self.link(now)
        return replace(self._page(now, link), link=link)

    def _shows_state(self, state: State, now: datetime, link: Link) -> bool:
        """Whether the State's own Page is up, rather than the disconnected clock."""
        ends_at = None if state.timer is None else state.timer.ends_at  # None unless running
        if ends_at is not None and ends_at > now:
            return True  # a running countdown is never interrupted by a Link loss
        expired = ends_at is not None
        return link is Link.LIVE and (self._fresh or not expired)

    def _page(self, now: datetime, link: Link) -> Screen:
        state = self._state
        if state is None or not self._shows_state(state, now, link):
            local = now.astimezone()
            return Screen(
                Page.DISCONNECTED,
                mode=Mode.DISCONNECTED.value,
                clock=f"{local:%H:%M}",
                date=f"{local:%A, %b} {local.day}",
            )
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
                    pause_for_meeting=link is Link.LIVE
                    and timer is not None
                    and timer.status is TimerStatus.RUNNING,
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
