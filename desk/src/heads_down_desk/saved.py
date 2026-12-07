"""What the app keeps on disk between runs: the countdown in progress and unsent Finished messages.

A countdown that runs out while the Link is down must be reported when it comes back, even if
the app was quit in between. `SavedCountdown` keeps a small JSON file beside the app's settings,
outside the repository, and replaces it atomically whenever what it holds changes. A file that
cannot be read is ignored with a warning, so a damaged file never stops the app.
"""

import json
import logging
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from heads_down.contract import ContractError, parse_finished, parse_state
from heads_down_desk.display import Countdown

if TYPE_CHECKING:
    from pathlib import Path

    from heads_down.contract import Finished

log = logging.getLogger(__name__)

VERSION = 1
"""The file's format version; a file with another is ignored."""

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class Saved:
    """What survives a restart.

    Attributes:
        countdown: The countdown in progress, or None when the last State had no timer.
        unsent: Finished messages not yet handed to the broker, oldest first.
    """

    countdown: Countdown | None = None
    unsent: tuple[Finished, ...] = field(default=())


def _instant(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _encode(saved: Saved) -> dict[str, Any]:
    countdown = saved.countdown
    return {
        "v": VERSION,
        "countdown": None
        if countdown is None
        else {
            "state": json.loads(countdown.state.to_json()),
            "started_at": _instant(countdown.started_at),
            "finished_for": _instant(countdown.finished_for),
        },
        "unsent": [json.loads(message.to_json()) for message in saved.unsent],
    }


def _decode(data: Any) -> Saved:  # noqa: ANN401 - parsed JSON of any shape
    if data["v"] != VERSION:
        msg = f"format version {data['v']!r}"
        raise ValueError(msg)
    raw = data["countdown"]
    countdown = None
    if raw is not None:
        finished_for = raw["finished_for"]
        countdown = Countdown(
            parse_state(json.dumps(raw["state"])),
            datetime.fromisoformat(raw["started_at"]),
            None if finished_for is None else datetime.fromisoformat(finished_for),
        )
    unsent = tuple(parse_finished(json.dumps(message)) for message in data["unsent"])
    return Saved(countdown, unsent)


def _key(saved: Saved) -> Saved:
    """Return `saved` without the State's `sent_at`, which changes with every republish."""
    countdown = saved.countdown
    if countdown is None:
        return saved
    return replace(
        saved, countdown=replace(countdown, state=replace(countdown.state, sent_at=_EPOCH))
    )


class SavedCountdown:
    """The countdown in progress and the unsent Finished messages, kept in a JSON file."""

    def __init__(self, path: Path) -> None:
        """Remember where the file is; it need not exist yet.

        Args:
            path: The JSON file.
        """
        self._path = path
        self._last: Saved | None = None

    def load(self) -> Saved:
        """Return what was saved, or nothing if there is no file or it cannot be read."""
        if not self._path.exists():
            return Saved()
        try:
            saved = _decode(json.loads(self._path.read_text()))
        except (OSError, ValueError, KeyError, TypeError, ContractError) as error:
            log.warning("ignoring the unreadable saved countdown in %s: %s", self._path, error)
            return Saved()
        self._last = _key(saved)
        return saved

    def save(self, saved: Saved) -> None:
        """Write `saved` atomically, unless only the State's `sent_at` has changed."""
        key = _key(saved)
        if key == self._last:
            return
        self._last = key
        self._path.parent.mkdir(parents=True, exist_ok=True)
        partial = self._path.with_suffix(".tmp")
        partial.write_text(json.dumps(_encode(saved), indent=2) + "\n")
        partial.replace(self._path)
