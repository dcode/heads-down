"""The Mode engine: turns what TaskNotes reports into the State the display renders.

Pure and synchronous, so it needs no I/O to test. This version knows `idle` and `focus`; later
Modes (break, meeting-soon, after-meeting) belong here too.
"""

from datetime import datetime, timedelta
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from heads_down.contract import MeetingRef, Mode, State, TaskRef, Timer, TimerKind, TimerStatus

if TYPE_CHECKING:
    from heads_down.contract import AgendaItem
    from heads_down.pomodoro import PomodoroStatus

ENDS_AT_JITTER_S = 2


class ModeEngine:
    """Holds the current Pomodoro, if any, and builds the State from it."""

    def __init__(self) -> None:
        """Start idle."""
        self._status: PomodoroStatus | None = None
        self._ends_at: datetime | None = None

    @property
    def focusing(self) -> bool:
        """Whether a Pomodoro is running or paused."""
        return self._status is not None

    @property
    def paused(self) -> bool:
        """Whether the Pomodoro is paused."""
        return self._status is not None and self._status.paused

    @property
    def task_id(self) -> str | None:
        """The Task of the Pomodoro in progress, if any."""
        return None if self._status is None else self._status.task_id

    def apply(self, status: PomodoroStatus | None, now: datetime) -> bool:
        """Adopt the Pomodoro TaskNotes reports.

        A running Pomodoro keeps its published `ends_at` while the new one is within a couple of
        seconds of it, so polling does not make the display jump.

        Args:
            status: The Pomodoro in progress, or None.
            now: The current time.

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
        return self._key() != before

    def _key(self) -> tuple[object, ...]:
        status = self._status
        if status is None:
            return ()
        left = None if status.paused else self._ends_at
        return (
            status.task_id,
            status.duration_s,
            status.paused,
            left,
            status.paused and status.remaining_s,
        )

    def state(  # noqa: PLR0913 - one keyword per thing a Mode can show
        self,
        now: datetime,
        *,
        agenda: tuple[AgendaItem, ...] = (),
        tasks: tuple[TaskRef, ...] = (),
        meeting: MeetingRef | None = None,
        after_meeting: MeetingRef | None = None,
        offer: TaskRef | None = None,
    ) -> State:
        """Build the State for the current Mode.

        `agenda` and `tasks` are shown only when idle. A `meeting` (one in its Break-in window)
        takes over: the Mode is `meeting-soon` and any Pomodoro is carried along unchanged. With no
        Pomodoro, an `after_meeting` (a Meeting that just ended) gives `after-meeting`, offering
        `offer` as the Task to start again.
        """
        status = self._status
        if status is None:
            if after_meeting is not None and meeting is None:
                return State(
                    mode=Mode.AFTER_MEETING, sent_at=now, meeting=after_meeting, task=offer
                )
            if meeting is not None:
                return State(mode=Mode.MEETING_SOON, sent_at=now, meeting=meeting)
            return State(mode=Mode.IDLE, sent_at=now, agenda=agenda, tasks=tasks)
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
