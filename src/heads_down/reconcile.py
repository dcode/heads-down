"""Records Pomodoros as time entries: finished while the Bridge was away, or stopped early.

TaskNotes has no endpoint that completes a Pomodoro, so the Bridge cannot create a Session. It
appends a time entry to the Task note's frontmatter instead (`timeEntries`, the list TaskNotes
itself reads for tracked time). The entry carries a `heads-down:` description; any such entry that
overlaps the interval covers it, so a repeated message, or the same Pomodoro reported by a second
display with a slightly different start time, is recognized and nothing is written twice.
A Pomodoro stopped early from the display gets an entry for the time worked (`record_stopped`).
The frontmatter is edited with a round-trip YAML parse, so formatting, comments and the note body
are left as they were.
"""

import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from io import StringIO
from typing import TYPE_CHECKING, Any

from ruamel.yaml import YAML, YAMLError
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from heads_down.contract import Finished, TimerKind
from heads_down.tasknotes import TaskNotesError

if TYPE_CHECKING:
    from pathlib import Path

    from heads_down.pomodoro import PomodoroApi

log = logging.getLogger(__name__)

MARKER_PREFIX = "heads-down:"
ENTRY_MARKER = f"{MARKER_PREFIX} Pomodoro finished while the Bridge was away"
STOPPED_MARKER = f"{MARKER_PREFIX} Pomodoro stopped early"
MIN_WORKED_S = 60
"""A stopped Pomodoro with less time worked than this is not worth an entry."""
_FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?\r?\n)---[ \t]*(?=\r?\n|\Z)", re.DOTALL)


@dataclass(frozen=True, slots=True)
class _Interval:
    task: str
    start: datetime
    end: datetime


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo else None


def _yaml() -> YAML:
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.indent(mapping=2, sequence=4, offset=2)
    yaml.width = 4096
    return yaml


class Reconciler:
    """Settles finished Pomodoros against TaskNotes' Sessions and the vault."""

    def __init__(self, vault: Path, pomodoro: PomodoroApi) -> None:
        """Create a reconciler.

        Args:
            vault: The vault's root directory.
            pomodoro: The TaskNotes Pomodoro API, which lists Sessions.
        """
        self._vault = vault.resolve()
        self._pomodoro = pomodoro

    async def settle(self, finished: Finished) -> bool:
        """Record a finished Pomodoro unless TaskNotes already has a Session for it.

        Args:
            finished: What the display reported.

        Returns:
            False if TaskNotes could not be asked, so the caller should try again later; True once
            the interval is recorded, was covered, or cannot be recorded at all.
        """
        if finished.kind is not TimerKind.POMODORO or not finished.task_id:
            return True
        interval = _Interval(finished.task_id, finished.started_at, finished.ended_at)
        try:
            covered = await self._covered(interval)
        except TaskNotesError as error:
            log.warning("cannot check TaskNotes Sessions yet: %s", error)
            return False
        if not covered:
            self._record(interval, ENTRY_MARKER)
        return True

    def record_stopped(self, task_id: str, stopped_at: datetime, worked_s: int) -> None:
        """Record the time worked on a Pomodoro stopped early, unless it is under a minute.

        The entry ends when the Pomodoro was stopped and is as long as the time worked, so the
        Task's tracked time leaves out the time spent paused.

        Args:
            task_id: The Task's path in the vault.
            stopped_at: When the Pomodoro was stopped.
            worked_s: Seconds the Pomodoro ran, pauses excluded.
        """
        if worked_s < MIN_WORKED_S:
            return
        interval = _Interval(task_id, stopped_at - timedelta(seconds=worked_s), stopped_at)
        self._record(interval, STOPPED_MARKER)

    async def _covered(self, interval: _Interval) -> bool:
        days = {interval.start.astimezone().date(), interval.end.astimezone().date()}
        for day in sorted(days):
            if any(self._overlaps(session, interval) for session in await self._sessions(day)):
                return True
        return False

    async def _sessions(self, day: date) -> list[Any]:
        data = await self._pomodoro.sessions(day)
        sessions = data.get("sessions") if isinstance(data, dict) else data
        return sessions if isinstance(sessions, list) else []

    @staticmethod
    def _overlaps(session: object, interval: _Interval) -> bool:
        if not isinstance(session, dict) or session.get("taskPath") != interval.task:
            return False
        start = _parse(session.get("startTime"))
        end = _parse(session.get("endTime"))
        if start is None or end is None:
            return False
        return start < interval.end and interval.start < end

    def _record(self, interval: _Interval, description: str) -> None:
        path = (self._vault / interval.task).resolve()
        if not path.is_relative_to(self._vault) or not path.is_file():
            log.warning("no Task note to record the Pomodoro on: %s", interval.task)
            return
        try:
            text = path.read_text(encoding="utf-8")
            updated = self._with_entry(text, interval, description)
        except OSError, UnicodeDecodeError, YAMLError, ValueError:
            log.warning("cannot read the Task note to record the Pomodoro: %s", interval.task)
            return
        if updated is None:
            return
        temporary = path.with_name(f".{path.name}.heads-down.tmp")
        temporary.write_text(updated, encoding="utf-8")
        temporary.replace(path)
        log.info("recorded a Pomodoro on %s", interval.task)

    def _with_entry(self, text: str, interval: _Interval, description: str) -> str | None:
        """Return `text` with the entry added, or None if it cannot or need not be."""
        match = _FRONTMATTER.match(text)
        if match is None:
            log.warning("Task note has no frontmatter: %s", interval.task)
            return None
        yaml = _yaml()
        data = yaml.load(match.group(1))
        if not isinstance(data, CommentedMap):
            log.warning("Task note frontmatter is not a mapping: %s", interval.task)
            return None
        entries = data.get("timeEntries")
        if not isinstance(entries, CommentedSeq):
            entries = CommentedSeq()
            data["timeEntries"] = entries
        if any(self._marked(entry, interval) for entry in entries):
            return None
        entries.append(
            {
                "startTime": _stamp(interval.start),
                "endTime": _stamp(interval.end),
                "description": description,
            }
        )
        out = StringIO()
        yaml.dump(data, out)
        return text[: match.start(1)] + out.getvalue() + text[match.end(1) :]

    @staticmethod
    def _marked(entry: object, interval: _Interval) -> bool:
        """Tell whether `entry` is one the Bridge wrote that overlaps `interval`.

        Two displays can report one Pomodoro with start times a little apart, so an overlapping
        entry of ours on the same Task note covers the interval, not only one with the same start.
        """
        if not isinstance(entry, dict):
            return False
        description = entry.get("description")
        if not isinstance(description, str) or not description.startswith(MARKER_PREFIX):
            return False
        start = _parse(entry.get("startTime"))
        end = _parse(entry.get("endTime"))
        if start is None or end is None:
            return False
        return start < interval.end and interval.start < end
