"""The TaskNotes client and its HTTP adapter (httpx's mock transport, never a real server)."""

import json
from datetime import date
from typing import TYPE_CHECKING, Any

import httpx
import pytest

from heads_down.config import TaskNotesConfig
from heads_down.contract import TaskRef
from heads_down.tasknotes import HttpTaskNotesApi, TaskNotesClient, TaskNotesError

CONFIG = TaskNotesConfig(url="http://127.0.0.1:8080/", token="fake")  # noqa: S106
if TYPE_CHECKING:
    from harness import FakeTaskNotes

TODAY = date(2026, 1, 5)


def api_with(handler: Any) -> HttpTaskNotesApi:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return HttpTaskNotesApi(CONFIG, client)


async def test_http_api_sends_the_bearer_token_and_json_body() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"success": True, "data": {}})

    reply = await api_with(handler).request("POST", "/api/tasks/query", {"a": 1})
    assert reply == {"success": True, "data": {}}
    assert str(seen[0].url) == "http://127.0.0.1:8080/api/tasks/query"
    assert seen[0].headers["Authorization"] == "Bearer fake"
    assert json.loads(seen[0].content) == {"a": 1}


async def test_http_api_builds_its_own_client_by_default() -> None:
    assert HttpTaskNotesApi(CONFIG)._client.timeout.read == 5.0  # noqa: SLF001


async def test_http_api_reports_an_unreachable_server() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        msg = "refused"
        raise httpx.ConnectError(msg, request=request)

    with pytest.raises(TaskNotesError, match="ConnectError"):
        await api_with(handler).request("GET", "/api/x")


async def test_http_api_reports_a_reply_that_is_not_json() -> None:
    with pytest.raises(TaskNotesError, match="not JSON"):
        await api_with(lambda _: httpx.Response(200, text="<html>")).request("GET", "/api/x")


async def test_http_api_reports_a_reply_that_is_not_an_object() -> None:
    with pytest.raises(TaskNotesError, match="not an object"):
        await api_with(lambda _: httpx.Response(200, json=[1])).request("GET", "/api/x")


async def test_http_api_passes_a_failure_envelope_through() -> None:
    reply = await api_with(
        lambda _: httpx.Response(401, json={"success": False, "error": "unauthorized"})
    ).request("GET", "/api/x")
    assert reply == {"success": False, "error": "unauthorized"}


async def test_client_reports_a_refusal_with_the_reason(tasknotes: FakeTaskNotes) -> None:
    tasknotes.stub("POST", "/api/tasks/query", {"success": False, "error": "unauthorized"})
    with pytest.raises(TaskNotesError, match="unauthorized"):
        await TaskNotesClient(tasknotes).today(TODAY, 25)


async def test_client_reports_a_refusal_without_a_reason(tasknotes: FakeTaskNotes) -> None:
    tasknotes.stub("POST", "/api/tasks/query", {"success": False})
    with pytest.raises(TaskNotesError, match="no reason given"):
        await TaskNotesClient(tasknotes).today(TODAY, 25)


@pytest.mark.parametrize(
    "data",
    [
        None,
        {},
        {"tasks": 3},
        {"tasks": [3]},
        {"tasks": [{"path": "a"}]},
        {"tasks": [{"path": "a", "title": ""}]},
        {"tasks": [{"id": "a", "title": "A"}]},
    ],
)
async def test_client_reports_an_unexpected_shape(tasknotes: FakeTaskNotes, data: Any) -> None:
    tasknotes.stub("POST", "/api/tasks/query", {"success": True, "data": data})
    with pytest.raises(TaskNotesError, match="unexpected shape"):
        await TaskNotesClient(tasknotes).today(TODAY, 25)


async def test_client_names_each_task_by_its_path(tasknotes: FakeTaskNotes) -> None:
    # TaskNotes' `id` is an optional frontmatter field; its API finds a Task by `path`.
    tasks = [
        {"path": "Tasks/a.md", "title": "A", "id": "task-123"},
        {"path": "Tasks/b.md", "title": "B"},
    ]
    tasknotes.stub_ok("POST", "/api/tasks/query", {"tasks": tasks})
    assert (await TaskNotesClient(tasknotes).today(TODAY, 25)).tasks == (
        TaskRef("Tasks/a.md", "A"),
        TaskRef("Tasks/b.md", "B"),
    )


@pytest.mark.parametrize(
    ("condition", "error"),
    [
        (
            {"property": "status.isCompleted", "operator": "is", "value": False},
            "Child 0: Operator 'is' is not valid for property 'status.isCompleted'",
        ),
        (
            {"id": "c1", "property": "nope", "operator": "is", "value": "x"},
            "Child 0: Unknown property: nope (condition 'c1')",
        ),
    ],
)
async def test_fake_refuses_a_query_tasknotes_would_refuse(
    tasknotes: FakeTaskNotes, condition: dict[str, Any], error: str
) -> None:
    tasknotes.stub_ok("POST", "/api/tasks/query", {"tasks": []})
    query = {"type": "group", "children": [{"type": "condition", **condition}]}
    reply = await tasknotes.request("POST", "/api/tasks/query", query)
    assert reply == {"success": False, "error": error}
