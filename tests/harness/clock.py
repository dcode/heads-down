"""An injectable clock whose time only moves when a test advances it."""

import asyncio
from datetime import UTC, datetime, timedelta


class FakeClock:
    """A deterministic clock with an awaitable `sleep`."""

    def __init__(self, start: datetime | None = None) -> None:
        self._now = start or datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
        self._sleepers: list[tuple[datetime, asyncio.Future[None]]] = []

    def now(self) -> datetime:
        """Return the current fake time (timezone-aware UTC)."""
        return self._now

    async def sleep(self, seconds: float) -> None:
        """Suspend until a test advances the clock past `seconds` from now."""
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._sleepers.append((self._now + timedelta(seconds=seconds), future))
        await future

    async def advance(self, seconds: float) -> None:
        """Move time forward, waking sleepers in deadline order as their time passes."""
        target = self._now + timedelta(seconds=seconds)
        while due := sorted(
            (item for item in self._sleepers if item[0] <= target), key=lambda item: item[0]
        ):
            deadline, future = due[0]
            self._sleepers.remove(due[0])
            self._now = deadline
            if not future.done():  # a sleeper cancelled with its task (an app that quit)
                future.set_result(None)
            await asyncio.sleep(0)
        self._now = target
        await asyncio.sleep(0)
