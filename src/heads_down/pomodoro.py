"""Pomodoro control through the TaskNotes HTTP API.

TaskNotes owns the timer. The Bridge sends it start, pause and resume requests and reads its
status back, so the status is the one source for the `focus` Mode (a pause made in Obsidian shows
up the same way as one made on the display).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from heads_down.tasknotes import TaskNotesError

if TYPE_CHECKING:
    from datetime import date

    from heads_down.tasknotes import TaskNotesApi

WEBHOOKS_PATH = "/api/webhooks"
COMPLETED_EVENT = "pomodoro.completed"
WEBHOOK_EVENTS = ("pomodoro.started", COMPLETED_EVENT, "pomodoro.interrupted")


@dataclass(frozen=True, slots=True)
class PomodoroStatus:
    """A work Pomodoro as TaskNotes reports it.

    Attributes:
        task_id: The Task's path in the vault.
        duration_s: Planned length in seconds.
        paused: Whether it is paused rather than running.
        remaining_s: Seconds left.
    """

    task_id: str
    duration_s: int
    paused: bool
    remaining_s: int


@dataclass(frozen=True, slots=True)
class BreakStatus:
    """A Break session as TaskNotes reports it.

    Attributes:
        duration_s: Planned length in seconds.
        remaining_s: Seconds left.
    """

    duration_s: int
    remaining_s: int


BREAK_TYPES = ("short-break", "long-break")


def parse_break(data: object) -> BreakStatus | None:
    """Read a status payload, returning None unless a Break session is in progress.

    Args:
        data: The `data` member of the status envelope.

    Returns:
        The Break in progress, or None.
    """
    if not isinstance(data, dict):
        return None
    session = data.get("currentSession")
    if not isinstance(session, dict) or session.get("type") not in BREAK_TYPES:
        return None
    planned = session.get("plannedDuration")
    remaining = data.get("timeRemaining")
    if not isinstance(planned, int | float) or not isinstance(remaining, int | float):
        return None
    if session.get("completed") or session.get("interrupted"):
        return None
    duration_s = int(planned * 60)
    return BreakStatus(duration_s, max(0, min(int(remaining), duration_s)))


def parse_status(data: object) -> PomodoroStatus | None:
    """Read a status payload, returning None when no work Pomodoro is in progress.

    Args:
        data: The `data` member of the status envelope.

    Returns:
        The Pomodoro in progress, or None.
    """
    if not isinstance(data, dict):
        return None
    session = data.get("currentSession")
    if not isinstance(session, dict) or session.get("type", "work") != "work":
        return None
    task_id = session.get("taskPath")
    planned = session.get("plannedDuration")
    remaining = data.get("timeRemaining")
    if not isinstance(task_id, str) or not task_id:
        return None
    if not isinstance(planned, int | float) or not isinstance(remaining, int | float):
        return None
    if session.get("completed") or session.get("interrupted"):
        return None
    duration_s = int(planned * 60)
    return PomodoroStatus(
        task_id=task_id,
        duration_s=duration_s,
        paused=not data.get("isRunning"),
        remaining_s=max(0, min(int(remaining), duration_s)),
    )


class PomodoroApi:
    """Start, pause, resume and read the Pomodoro, and register webhooks."""

    def __init__(self, api: TaskNotesApi | None) -> None:
        """Wrap a TaskNotes client; with None every call fails as if TaskNotes were unreachable."""
        self._api = api

    async def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:  # noqa: ANN401 - JSON
        if self._api is None:
            msg = "TaskNotes is not configured"
            raise TaskNotesError(msg)
        envelope = await self._api.request(method, path, body)
        if not envelope.get("success"):
            msg = f"TaskNotes {method} {path} failed: {envelope.get('error', 'unknown error')}"
            raise TaskNotesError(msg)
        return envelope.get("data")

    async def start(self, task_id: str) -> None:
        """Start a Pomodoro on a Task."""
        await self._call("POST", "/api/pomodoro/start", {"taskId": task_id})

    async def pause(self) -> None:
        """Pause the running Pomodoro."""
        await self._call("POST", "/api/pomodoro/pause")

    async def resume(self) -> None:
        """Resume the paused Pomodoro."""
        await self._call("POST", "/api/pomodoro/resume")

    async def stop(self) -> None:
        """Stop the running session; TaskNotes records it as interrupted."""
        await self._call("POST", "/api/pomodoro/stop")

    async def read(self) -> tuple[PomodoroStatus | None, BreakStatus | None]:
        """Return the work Pomodoro and the Break in progress; at most one of them is set."""
        data = await self._call("GET", "/api/pomodoro/status")
        return parse_status(data), parse_break(data)

    async def sessions(self, day: date) -> object:
        """Return TaskNotes' Pomodoro Sessions for a day, as the API reports them."""
        return await self._call("GET", f"/api/pomodoro/sessions?date={day.isoformat()}")

    async def register_webhook(self, url: str, secret: str) -> None:
        """Register `url` for Pomodoro events, replacing an earlier registration of the same URL."""
        existing = await self._call("GET", WEBHOOKS_PATH)
        hooks = existing.get("webhooks") if isinstance(existing, dict) else existing
        for hook in hooks if isinstance(hooks, list) else []:
            if isinstance(hook, dict) and hook.get("url") == url and hook.get("id"):
                await self._call("DELETE", f"{WEBHOOKS_PATH}/{hook['id']}")
        await self._call(
            "POST",
            WEBHOOKS_PATH,
            {"url": url, "events": list(WEBHOOK_EVENTS), "secret": secret, "active": True},
        )
