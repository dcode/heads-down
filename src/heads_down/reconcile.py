"""Records Pomodoros that finished while the Bridge was away and TaskNotes has no Session for.

TaskNotes has no endpoint that completes a Pomodoro, so the Bridge cannot create a Session. It
appends a time entry to the Task note's frontmatter instead (`timeEntries`, the list TaskNotes
itself reads for tracked time). The entry carries a `heads-down:` description; any such entry that
overlaps the interval covers it, so a repeated message, or the same Pomodoro reported by a second
display with a slightly different start time, is recognized and nothing is written twice.
The frontmatter is edited with a round-trip YAML parse, so formatting, comments and the note body
are left as they were.
"""

import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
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

ENTRY_MARKER = "heads-down: Pomodoro finished while the Bridge was away"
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
            self._record(interval)
        return True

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

    def _record(self, interval: _Interval) -> None:
        path = (self._vault / interval.task).resolve()
        if not path.is_relative_to(self._vault) or not path.is_file():
            log.warning("no Task note to record the Pomodoro on: %s", interval.task)
            return
        try:
            text = path.read_text(encoding="utf-8")
            updated = self._with_entry(text, interval)
        except OSError, UnicodeDecodeError, YAMLError, ValueError:
            log.warning("cannot read the Task note to record the Pomodoro: %s", interval.task)
            return
        if updated is None:
            return
        temporary = path.with_name(f".{path.name}.heads-down.tmp")
        temporary.write_text(updated, encoding="utf-8")
        temporary.replace(path)
        log.info("recorded a Pomodoro on %s", interval.task)

    def _with_entry(self, text: str, interval: _Interval) -> str | None:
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
                "description": ENTRY_MARKER,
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
        if not isinstance(entry, dict) or entry.get("description") != ENTRY_MARKER:
            return False
        start = _parse(entry.get("startTime"))
        end = _parse(entry.get("endTime"))
        if start is None or end is None:
            return False
        return start < interval.end and interval.start < end
