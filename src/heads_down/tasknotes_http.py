"""The real TaskNotes HTTP API client, on the standard library only (ADR 0001).

It satisfies `pomodoro.TaskNotesApi`. Failures never raise: a refused connection, an HTTP error
status or a body that is not a JSON envelope all come back as `{"success": false, "error": ...}`,
so callers handle one shape. The error text never includes the token.
"""

import asyncio
import json
import urllib.error
import urllib.request
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from heads_down.config import TaskNotesConfig

TIMEOUT_S = 5


class HttpTaskNotes:
    """Talks to the TaskNotes HTTP API with a bearer token."""

    def __init__(self, config: TaskNotesConfig) -> None:
        """Remember where the API is and the token to present."""
        if not config.url.startswith(("http://", "https://")):
            msg = "tasknotes.url must start with http:// or https://"
            raise ValueError(msg)
        self._base = config.url.rstrip("/")
        self._token = config.token

    async def request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Send a request off the event loop and return the JSON envelope."""
        return await asyncio.to_thread(self._request, method, path, body)

    def _request(self, method: str, path: str, body: dict[str, Any] | None) -> dict[str, Any]:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(  # noqa: S310 - scheme checked in __init__
            self._base + path,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310
                envelope = json.load(response)
        except urllib.error.HTTPError as error:
            return {"success": False, "error": f"HTTP {error.code}"}
        except (OSError, ValueError) as error:
            return {"success": False, "error": type(error).__name__}
        if not isinstance(envelope, dict):
            return {"success": False, "error": "response is not a JSON object"}
        return envelope
