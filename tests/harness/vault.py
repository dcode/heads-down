"""A temporary Obsidian vault with Meeting and daily notes written the way the real tools do."""

import json
from pathlib import Path
from typing import Any


def _frontmatter(fields: dict[str, Any]) -> str:
    # JSON scalars and flow collections are valid YAML, so no YAML library is needed to write.
    lines = [f"{key}: {json.dumps(value)}" for key, value in fields.items()]
    return "---\n" + "\n".join(lines) + "\n---\n"


class TempVault:
    """Writes notes under a temporary directory and exposes its root."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def write_meeting(
        self, name: str, title: str, start: str, end: str | None = None, **extra: Any
    ) -> Path:
        """Write a Meeting note; `start`/`end` are local `YYYY-MM-DDTHH:MM`. No `end` is allowed."""
        fields: dict[str, Any] = {"title": title, "date": start[:10], "start": start}
        if end is not None:
            fields["end"] = end
        fields |= extra
        fields["tags"] = ["meeting"]
        return self._write(f"Meetings/{name}.md", fields)

    def write_daily(
        self,
        date: str,
        timeblocks: list[dict[str, str]] | None = None,
        relative: str | None = None,
    ) -> Path:
        """Write a daily note for `date` (`YYYY-MM-DD`) with optional Time blocks.

        It goes to `Daily/<date>.md` unless `relative` names another path in the vault.
        """
        fields: dict[str, Any] = {"date": date, "tags": ["daily"]}
        if timeblocks is not None:
            fields["timeblocks"] = timeblocks
        return self._write(relative or f"Daily/{date}.md", fields)

    def write_json(self, relative: str, text: str) -> None:
        """Write an Obsidian settings file such as `.obsidian/daily-notes.json`, verbatim."""
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def write_task(self, relative: str, text: str) -> Path:
        """Write a Task note verbatim, so a test controls its formatting, comments and body."""
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def _write(self, relative: str, fields: dict[str, Any]) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_frontmatter(fields), encoding="utf-8")
        return path
