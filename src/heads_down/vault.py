"""Reads the day's agenda from the Obsidian vault.

Meetings come from notes carrying the meeting tag, Time blocks from the daily note's `timeblocks`
frontmatter. Notes are written by other tools, so a note that cannot be read or does not have the
fields it needs is skipped rather than allowed to stop the Bridge.
"""

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from ruamel.yaml import YAML, YAMLError

from heads_down.contract import AgendaItem, AgendaKind

if TYPE_CHECKING:
    from pathlib import Path

    from heads_down.config import VaultConfig

LOCAL_DATETIME = "%Y-%m-%dT%H:%M"
DEFAULT_DAILY_FORMAT = "YYYY-MM-DD"  # Obsidian's Daily notes default, in Moment.js tokens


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
        """Return the Time blocks in `day`'s daily note, skipping incomplete ones."""
        blocks = _frontmatter(self._daily_note(day)).get("timeblocks")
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

    def _daily_note(self, day: date) -> Path:
        template = self._config.daily_note_path
        if template is None:
            template = self._obsidian_daily_note_template()
        name = template.replace("YYYY", f"{day:%Y}").replace("MM", f"{day:%m}")
        return self._config.path / name.replace("DD", f"{day:%d}")

    def _obsidian_daily_note_template(self) -> str:
        """Build the path template from Obsidian's Daily notes setting (folder and format)."""
        try:
            settings = json.loads(
                (self._config.path / ".obsidian/daily-notes.json").read_text(encoding="utf-8")
            )
        except OSError, ValueError:
            settings = {}
        if not isinstance(settings, dict):
            settings = {}
        folder = settings.get("folder")
        name = settings.get("format")
        folder = folder.strip("/") if isinstance(folder, str) else ""
        name = name if isinstance(name, str) and name else DEFAULT_DAILY_FORMAT
        return f"{folder}/{name}.md" if folder else f"{name}.md"
