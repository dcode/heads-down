"""Reads the day's agenda from the Obsidian vault.

Meetings come from notes carrying the meeting tag, Time blocks from the daily note's `timeblocks`
frontmatter. Notes are written by other tools, so a note that cannot be read or does not have the
fields it needs is skipped rather than allowed to stop the Bridge.

The daily note is found as Obsidian's daily-notes library finds it, which TaskNotes uses to write
Time blocks: the Periodic Notes plugin's daily settings when that plugin is enabled and handles
daily notes, otherwise the core Daily notes setting. A folder and Moment.js format in the
Bridge's config override both.
"""

import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from ruamel.yaml import YAML, YAMLError

from heads_down.contract import AgendaItem, AgendaKind
from heads_down.moment import format_moment

if TYPE_CHECKING:
    from pathlib import Path

    from heads_down.config import VaultConfig

LOCAL_DATETIME = "%Y-%m-%dT%H:%M"
DEFAULT_DAILY_FORMAT = "YYYY-MM-DD"  # Obsidian's Daily notes default, in Moment.js tokens
PERIODIC_NOTES = "periodic-notes"
TASKNOTES_SETTINGS = ".obsidian/plugins/tasknotes/data.json"
DEFAULT_POMODORO_MINUTES = 25  # TaskNotes' own default `pomodoroWorkDuration`

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Meeting:
    """A Meeting read from a note.

    Attributes:
        title: The Meeting title.
        start: Local start (naive).
        end: Local end (naive), the configured default length after `start` when the note has none.
        skipped: True for a cancelled or declined Meeting, which never triggers Break-in and is
            not shown on the agenda.
    """

    title: str
    start: datetime
    end: datetime
    skipped: bool = False

    def to_agenda_item(self) -> AgendaItem:
        """Return the agenda entry for this Meeting."""
        return AgendaItem(
            AgendaKind.MEETING, self.title, self.start.strftime("%H:%M"), self.end.strftime("%H:%M")
        )


def _frontmatter(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
        if not text.startswith("---"):
            return {}
        _, block, *_ = text.split("---", 2)
        data = YAML(typ="safe").load(block)
    except OSError, UnicodeDecodeError, YAMLError, ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _local(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, str):
        try:
            return datetime.strptime(value, LOCAL_DATETIME)  # noqa: DTZ007 - local wall clock
        except ValueError:
            return None
    return None


def _clock(value: object) -> str | None:
    if isinstance(value, str):
        try:
            return datetime.strptime(value, "%H:%M").strftime("%H:%M")  # noqa: DTZ007 - a clock time has no zone
        except ValueError:
            return None
    return None


def _tags(fields: dict[str, Any]) -> set[str]:
    raw = fields.get("tags")
    items = raw.replace(",", " ").split() if isinstance(raw, str) else raw
    if not isinstance(items, list):
        return set()
    return {item.removeprefix("#") for item in items if isinstance(item, str)}


class VaultReader:
    """Reads Meetings and Time blocks for a day."""

    def __init__(self, config: VaultConfig) -> None:
        """Create a reader.

        Args:
            config: Where the vault is and how its notes are named.
        """
        self._config = config
        self._reported: Path | None = None

    def meetings(self, day: date) -> list[Meeting]:
        """Return the Meetings that start on `day`, earliest first."""
        found: list[Meeting] = []
        for path in self._config.path.rglob("*.md"):
            fields = _frontmatter(path)
            start = _local(fields.get("start"))
            title = fields.get("title")
            if (
                start is None
                or start.date() != day
                or not isinstance(title, str)
                or self._config.meeting_tag not in _tags(fields)
            ):
                continue
            default_end = start + timedelta(minutes=self._config.default_meeting_minutes)
            end = _local(fields.get("end")) or default_end
            response = fields.get("response")
            declined = isinstance(response, str) and response.casefold() == "declined"
            skipped = fields.get("cancelled") is True or declined
            found.append(Meeting(title, start, end, skipped=skipped))
        return sorted(found, key=lambda meeting: meeting.start)

    def time_blocks(self, day: date) -> list[AgendaItem]:
        """Return the Time blocks in `day`'s daily note, skipping incomplete ones.

        A missing daily note is logged once per day, since every agenda then lacks Time blocks.
        """
        note = self._daily_note(day)
        if not note.is_file() and note != self._reported:
            self._reported = note
            log.warning("no daily note at %s, so the agenda has no Time blocks", note)
        blocks = _frontmatter(note).get("timeblocks")
        if not isinstance(blocks, list):
            return []
        items = []
        for block in blocks:
            if not isinstance(block, dict):
                continue
            title = block.get("title")
            start = _clock(block.get("startTime"))
            end = _clock(block.get("endTime"))
            if isinstance(title, str) and title and start and end:
                items.append(AgendaItem(AgendaKind.TIME_BLOCK, title, start, end))
        return items

    def agenda(self, day: date) -> tuple[AgendaItem, ...]:
        """Return the agenda entries for `day`, earliest first.

        Cancelled and declined Meetings are left out.
        """
        items = [meeting.to_agenda_item() for meeting in self.meetings(day) if not meeting.skipped]
        items += self.time_blocks(day)
        return tuple(sorted(items, key=lambda item: (item.start, item.end)))

    def pomodoro_minutes(self) -> int:
        """Return TaskNotes' Pomodoro length in minutes, from its settings in the vault.

        TaskNotes' HTTP API does not expose its settings; Obsidian saves them in the vault as
        they change. Missing or unusable settings give TaskNotes' default.
        """
        settings = self._json(TASKNOTES_SETTINGS)
        minutes = settings.get("pomodoroWorkDuration") if isinstance(settings, dict) else None
        if isinstance(minutes, (int, float)) and not isinstance(minutes, bool) and minutes >= 1:
            return int(minutes)
        return DEFAULT_POMODORO_MINUTES

    def _daily_note(self, day: date) -> Path:
        folder, name = self._daily_settings()
        folder = folder.strip("/")
        relative = format_moment(day, name) + ".md"
        return self._config.path / folder / relative if folder else self._config.path / relative

    def _daily_settings(self) -> tuple[str, str]:
        """Return the daily notes' folder and Moment.js format, in the order Obsidian uses."""
        if self._config.daily_note_folder is not None or self._config.daily_note_format is not None:
            return (
                self._config.daily_note_folder or "",
                self._config.daily_note_format or DEFAULT_DAILY_FORMAT,
            )
        settings = self._periodic_daily_settings() or self._json(".obsidian/daily-notes.json")
        if not isinstance(settings, dict):
            settings = {}
        folder, name = settings.get("folder"), settings.get("format")
        return (
            folder if isinstance(folder, str) else "",
            name if isinstance(name, str) and name else DEFAULT_DAILY_FORMAT,
        )

    def _periodic_daily_settings(self) -> dict[str, Any]:
        """Periodic Notes' daily settings when it is enabled and handles daily notes, else {}."""
        enabled = self._json(".obsidian/community-plugins.json")
        if not isinstance(enabled, list) or PERIODIC_NOTES not in enabled:
            return {}
        settings = self._json(f".obsidian/plugins/{PERIODIC_NOTES}/data.json")
        daily = settings.get("daily") if isinstance(settings, dict) else None
        return daily if isinstance(daily, dict) and daily.get("enabled") is True else {}

    def _json(self, relative: str) -> object:
        """Read an Obsidian settings file; None if it is missing or not JSON."""
        try:
            return json.loads((self._config.path / relative).read_text(encoding="utf-8"))
        except OSError, ValueError:
            return None
