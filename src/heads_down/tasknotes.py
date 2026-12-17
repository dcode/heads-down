"""A TaskNotes client: asks the HTTP API which Tasks are on today's list.

`TaskNotesApi` is the one seam: `request` returns the decoded JSON envelope
(`{"success": ..., "data": ...}`). `HttpTaskNotesApi` implements it with `httpx`; tests use the
harness fake. `TaskNotesClient` turns envelopes into domain values and raises `TaskNotesError`
for anything that is not a usable answer.
"""

import itertools
from typing import TYPE_CHECKING, Any, Protocol

import httpx

from heads_down.contract import ContractError, TaskRef
from heads_down.errors import HeadsDownError

if TYPE_CHECKING:
    from datetime import date

    from heads_down.config import TaskNotesConfig

REQUEST_TIMEOUT_S = 5.0


class TaskNotesError(HeadsDownError):
    """TaskNotes did not give a usable answer (unreachable, refused or malformed)."""


class TaskNotesApi(Protocol):
    """The slice of the TaskNotes HTTP API the Bridge uses."""

    async def request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Send a request and return the decoded JSON envelope.

        Raises:
            TaskNotesError: If the request cannot be made or the reply is not a JSON object.
        """
        ...


class HttpTaskNotesApi:
    """Talks to a real TaskNotes over HTTP with a bearer token."""

    def __init__(self, config: TaskNotesConfig, client: httpx.AsyncClient | None = None) -> None:
        """Create the API.

        Args:
            config: Base URL and token.
            client: An HTTP client to use instead of a new one (tests pass a mock transport).
        """
        self._client = client or httpx.AsyncClient(timeout=REQUEST_TIMEOUT_S)
        self._base = config.url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {config.token}"}

    async def request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Send a request and return the decoded JSON envelope."""
        try:
            response = await self._client.request(
                method, self._base + path, json=body, headers=self._headers
            )
            decoded = response.json()
        except httpx.HTTPError as error:
            msg = f"TaskNotes request failed: {type(error).__name__}"
            raise TaskNotesError(msg) from None
        except ValueError:
            msg = f"TaskNotes answered {method} {path} with something that is not JSON"
            raise TaskNotesError(msg) from None
        if not isinstance(decoded, dict):
            msg = f"TaskNotes answered {method} {path} with something that is not an object"
            raise TaskNotesError(msg)
        return decoded


def _condition(
    ids: itertools.count[int], prop: str, operator: str, value: str | None = None
) -> dict[str, Any]:
    return {
        "type": "condition",
        "id": f"c{next(ids)}",
        "property": prop,
        "operator": operator,
        "value": value,
    }


def today_query(today: date) -> dict[str, Any]:
    """Build the FilterQuery for open, unarchived Tasks due or scheduled on `today`.

    TaskNotes accepts only `is-checked`/`is-not-checked`, with no value, on its boolean
    properties (`status.isCompleted`, `archived`); dates take `is` with `YYYY-MM-DD`.
    """
    ids = itertools.count(1)
    day = today.isoformat()
    return {
        "type": "group",
        "id": "root",
        "conjunction": "and",
        "children": [
            _condition(ids, "status.isCompleted", "is-not-checked"),
            _condition(ids, "archived", "is-not-checked"),
            {
                "type": "group",
                "id": "when",
                "conjunction": "or",
                "children": [
                    _condition(ids, "due", "is", day),
                    _condition(ids, "scheduled", "is", day),
                ],
            },
        ],
    }


def _task_ref(item: Any) -> TaskRef:  # noqa: ANN401 - JSON
    """Name a TaskNotes task by its `path`, the key its API finds a Task by.

    TaskNotes' own `id` is an optional frontmatter field that older Tasks lack, so it cannot
    stand in for the path (`/api/pomodoro/start` and the status's `taskPath` both use the path).
    """
    return TaskRef.from_dict({"id": item["path"], "title": item["title"]})


class TaskNotesClient:
    """Domain-level queries over a `TaskNotesApi`."""

    def __init__(self, api: TaskNotesApi) -> None:
        """Wrap an API."""
        self._api = api

    async def today_tasks(self, today: date) -> tuple[TaskRef, ...]:
        """Return the open, unarchived Tasks due or scheduled on `today`.

        Raises:
            TaskNotesError: If TaskNotes fails or answers with an unexpected shape.
        """
        envelope = await self._api.request("POST", "/api/tasks/query", today_query(today))
        if envelope.get("success") is not True:
            msg = f"TaskNotes refused the task query: {envelope.get('error', 'no reason given')}"
            raise TaskNotesError(msg)
        try:
            return tuple(_task_ref(item) for item in envelope["data"]["tasks"])
        except KeyError, TypeError, ContractError:
            msg = "TaskNotes task query answered with an unexpected shape"
            raise TaskNotesError(msg) from None
