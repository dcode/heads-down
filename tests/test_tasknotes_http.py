"""The real TaskNotes client, with `urlopen` replaced so nothing leaves the process."""

import io
import json
import urllib.error
import urllib.request
from typing import Any

import pytest

from heads_down import tasknotes_http
from heads_down.config import TaskNotesConfig
from heads_down.tasknotes_http import HttpTaskNotes

CONFIG = TaskNotesConfig(url="http://127.0.0.1:8080/", token="secret-token")  # noqa: S106


class Opener:
    def __init__(self, reply: Any) -> None:
        self.reply = reply
        self.requests: list[urllib.request.Request] = []

    def __call__(self, request: urllib.request.Request, timeout: float) -> io.BytesIO:  # noqa: ARG002
        self.requests.append(request)
        if isinstance(self.reply, Exception):
            raise self.reply
        return io.BytesIO(self.reply)


def install(monkeypatch: pytest.MonkeyPatch, reply: Any) -> Opener:
    opener = Opener(reply)
    monkeypatch.setattr(tasknotes_http.urllib.request, "urlopen", opener)
    return opener


async def test_a_request_carries_the_bearer_token_and_json_body_and_returns_the_envelope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opener = install(monkeypatch, json.dumps({"success": True, "data": {"x": 1}}).encode())

    envelope = await HttpTaskNotes(CONFIG).request("POST", "/api/pomodoro/start", {"taskId": "a"})

    assert envelope == {"success": True, "data": {"x": 1}}
    (request,) = opener.requests
    assert request.full_url == "http://127.0.0.1:8080/api/pomodoro/start"
    assert request.get_method() == "POST"
    assert request.get_header("Authorization") == "Bearer secret-token"
    assert request.data == b'{"taskId": "a"}'


async def test_a_get_sends_no_body(monkeypatch: pytest.MonkeyPatch) -> None:
    opener = install(monkeypatch, b'{"success": true}')
    await HttpTaskNotes(CONFIG).request("GET", "/api/pomodoro/status")
    assert opener.requests[0].data is None


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        (urllib.error.HTTPError("u", 401, "no", None, None), "HTTP 401"),  # ty: ignore[invalid-argument-type]
        (ConnectionRefusedError(), "ConnectionRefusedError"),
        (b"<html>", "JSONDecodeError"),
        (b"[1]", "response is not a JSON object"),
    ],
)
async def test_failures_come_back_as_an_error_envelope_without_the_token(
    monkeypatch: pytest.MonkeyPatch, reply: Any, error: str
) -> None:
    install(monkeypatch, reply)

    envelope = await HttpTaskNotes(CONFIG).request("GET", "/x")

    assert envelope == {"success": False, "error": error}


def test_a_url_without_http_scheme_is_refused() -> None:
    with pytest.raises(ValueError, match="http"):
        HttpTaskNotes(TaskNotesConfig(url="file:///etc/passwd", token="t"))  # noqa: S106
