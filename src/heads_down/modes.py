"""The Mode engine: turns what TaskNotes reports into the State the display renders.

Pure and synchronous, so it needs no I/O to test. This version knows `idle`, `focus` and `break`;
later Modes (meeting-soon, after-meeting) belong here too.
"""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from heads_down.contract import MeetingRef, Mode, State, TaskRef, Timer, TimerKind, TimerStatus

if TYPE_CHECKING:
    from heads_down.contract import AgendaItem
    from heads_down.pomodoro import BreakStatus, PomodoroStatus

ENDS_AT_JITTER_S = 2


@dataclass(frozen=True, slots=True)
class _Rest:
    """A Break in progress, and the Task whose Pomodoro it follows."""

    duration_s: int
    ends_at: datetime
    after: str | None


@dataclass(frozen=True, slots=True)
class Today:
    """Today's lists, which go into every State.

    Attributes:
        agenda: Today's Meetings and Time blocks.
        tasks: Today's startable Tasks.
    """

    agenda: tuple[AgendaItem, ...] = ()
    tasks: tuple[TaskRef, ...] = ()


class ModeEngine:
    """Holds the current Pomodoro or Break, if any, and builds the State from it."""

    def __init__(self, *, allow_skip_break: bool = False) -> None:
        """Start idle.

        Args:
            allow_skip_break: Whether a Break may be skipped.
        """
        self._allow_skip_break = allow_skip_break
        self._status: PomodoroStatus | None = None
        self._ends_at: datetime | None = None
        self._rest: _Rest | None = None
        self._last_task: str | None = None

    @property
    def focusing(self) -> bool:
        """Whether a Pomodoro is running or paused."""
        return self._status is not None

    @property
    def paused(self) -> bool:
        """Whether the Pomodoro is paused."""
        return self._status is not None and self._status.paused

    @property
    def resting(self) -> bool:
        """Whether a Break is in progress."""
        return self._rest is not None

    @property
    def task_id(self) -> str | None:
        """The Task of the Pomodoro in progress, if any."""
        return None if self._status is None else self._status.task_id

    @property
    def can_skip_break(self) -> bool:
        """Whether a `skip_break` Command would be honored right now."""
        return self._allow_skip_break and self._rest is not None

    def begin_break(self, now: datetime, duration_s: int) -> None:
        """Start a Break after the Pomodoro that just completed."""
        self._status = self._ends_at = None
        self._rest = _Rest(duration_s, now + timedelta(seconds=duration_s), self._last_task)

    def skip_break(self) -> None:
        """End the Break early."""
        self._rest = None

    def apply(
        self, status: PomodoroStatus | None, now: datetime, rest: BreakStatus | None = None
    ) -> bool:
        """Adopt the Pomodoro or Break TaskNotes reports.

        A running Pomodoro or Break keeps its published `ends_at` while the new one is within a
        couple of seconds of it, so polling does not make the display jump. A Break the Bridge
        started itself lasts until it runs out or a Pomodoro starts, even though TaskNotes reports
        nothing; one TaskNotes reports takes over its countdown.

        Args:
            status: The work Pomodoro in progress, or None.
            now: The current time.
            rest: The Break status in progress, or None.

        Returns:
            Whether the State changed.
        """
        ends_at = None
        if status is not None and not status.paused:
            ends_at = now + timedelta(seconds=status.remaining_s)
            old = self._ends_at
            if old is not None and abs((ends_at - old).total_seconds()) <= ENDS_AT_JITTER_S:
                ends_at = old
        before = self._key()
        self._status, self._ends_at = status, ends_at
        if status is not None:
            self._last_task = status.task_id
        self._rest = self._next_rest(status, rest, now)
        return self._key() != before

    def _next_rest(
        self, status: PomodoroStatus | None, reported: BreakStatus | None, now: datetime
    ) -> _Rest | None:
        current = self._rest
        if status is not None:
            return None
        if reported is not None:
            ends_at = now + timedelta(seconds=reported.remaining_s)
            if current is not None and abs((ends_at - current.ends_at).total_seconds()) <= (
                ENDS_AT_JITTER_S
            ):
                ends_at = current.ends_at
            return _Rest(reported.duration_s, ends_at, self._last_task)
        return current if current is not None and now < current.ends_at else None

    def _key(self) -> tuple[object, ...]:
        rest = None if self._rest is None else (self._rest.duration_s, self._rest.ends_at)
        status = self._status
        if status is None:
            return (rest,)
        left = None if status.paused else self._ends_at
        return (
            status.task_id,
            status.duration_s,
            status.paused,
            left,
            status.paused and status.remaining_s,
            rest,
        )

    def state(
        self,
        now: datetime,
        today: Today,
        *,
        meeting: MeetingRef | None = None,
        after_meeting: MeetingRef | None = None,
        offer: TaskRef | None = None,
    ) -> State:
        """Build the State for the current Mode.

        `today`'s lists go into every State, so the display can show them while looking away
        from a timer; in a Break the first Task other than the one just worked on is offered as
        the next one. A `meeting` (one in its Break-in window) takes over: the Mode is
        `meeting-soon` and any Pomodoro is carried along unchanged. With no Pomodoro, an
        `after_meeting` (a Meeting that just ended) gives `after-meeting`, offering `offer` as the
        Task to start again.
        """
        state = self._mode_state(now, today.tasks, meeting, after_meeting, offer)
        return replace(state, agenda=today.agenda, tasks=today.tasks)

    def _mode_state(
        self,
        now: datetime,
        tasks: tuple[TaskRef, ...],
        meeting: MeetingRef | None,
        after_meeting: MeetingRef | None,
        offer: TaskRef | None,
    ) -> State:
        """Build the State for the current Mode, without today's lists."""
        status = self._status
        rest = self._rest
        if status is None and meeting is None and rest is not None and now < rest.ends_at:
            timer = Timer(
                TimerKind.BREAK, TimerStatus.RUNNING, rest.duration_s, ends_at=rest.ends_at
            )
            upcoming = next((task for task in tasks if task.id != rest.after), None)
            return State(
                mode=Mode.BREAK,
                sent_at=now,
                timer=timer,
                task=upcoming,
                skip_break_allowed=self._allow_skip_break,
            )
        if status is None:
            if after_meeting is not None and meeting is None:
                return State(
                    mode=Mode.AFTER_MEETING, sent_at=now, meeting=after_meeting, task=offer
                )
            if meeting is not None:
                return State(mode=Mode.MEETING_SOON, sent_at=now, meeting=meeting)
            return State(mode=Mode.IDLE, sent_at=now)
        timer = Timer(
            TimerKind.POMODORO,
            TimerStatus.PAUSED if status.paused else TimerStatus.RUNNING,
            status.duration_s,
            ends_at=self._ends_at,
            remaining_s=status.remaining_s if status.paused else None,
        )
        task = TaskRef(status.task_id, PurePosixPath(status.task_id).stem)
        mode = Mode.FOCUS if meeting is None else Mode.MEETING_SOON
        return State(mode=mode, sent_at=now, timer=timer, task=task, meeting=meeting)
