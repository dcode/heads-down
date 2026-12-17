"""A fake TaskNotes HTTP API and a signed webhook sender."""

import hashlib
import hmac
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class Call:
    """One request the Bridge made to the fake API."""

    method: str
    path: str
    body: dict[str, Any] | None


# The operators TaskNotes accepts per filter property, from its `FilterUtils` (the properties the
# Bridge queries on). Boolean properties take `is-checked`/`is-not-checked` with no value.
_DATE_OPERATORS = (
    "is",
    "is-not",
    "is-before",
    "is-after",
    "is-on-or-before",
    "is-on-or-after",
    "is-empty",
    "is-not-empty",
)
_BOOLEAN_OPERATORS = ("is-checked", "is-not-checked")
QUERY_OPERATORS: dict[str, tuple[str, ...]] = {
    "due": _DATE_OPERATORS,
    "scheduled": _DATE_OPERATORS,
    "archived": _BOOLEAN_OPERATORS,
    "status.isCompleted": _BOOLEAN_OPERATORS,
}


def query_error(node: dict[str, Any]) -> str | None:
    """Return the error TaskNotes gives for an invalid filter query, or None if it is valid.

    Unknown properties are refused too, so a property the Bridge starts using must be added to
    `QUERY_OPERATORS` from TaskNotes' own list.
    """
    if node.get("type") == "group":
        for index, child in enumerate(node.get("children", [])):
            if (error := query_error(child)) is not None:
                return f"Child {index}: {error}"
        return None
    prop, operator = node.get("property"), node.get("operator")
    if prop not in QUERY_OPERATORS:
        return f"Unknown property: {prop} (condition '{node.get('id')}')"
    if operator not in QUERY_OPERATORS[prop]:
        return f"Operator '{operator}' is not valid for property '{prop}'"
    return None


class FakeTaskNotes:
    """Stands in for the TaskNotes HTTP API.

    Stub a response per `(method, path)` with `stub`. Several stubs queue up in order and the
    last one repeats. An unstubbed route answers like the real API does on failure, and so does a
    task query with an operator TaskNotes does not accept for its property.
    """

    def __init__(self) -> None:
        self.calls: list[Call] = []
        self._stubs: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self._effects: dict[tuple[str, str], Callable[[], None]] = {}

    def stub(self, method: str, path: str, *responses: dict[str, Any]) -> None:
        """Queue responses for a route; each is the full JSON envelope."""
        self._stubs[(method.upper(), path)] = list(responses)

    def stub_ok(self, method: str, path: str, data: Any = None) -> None:
        """Stub a success envelope `{"success": true, "data": data}`."""
        self.stub(method, path, {"success": True, "data": {} if data is None else data})

    def on_call(self, method: str, path: str, effect: Callable[[], None]) -> None:
        """Run `effect` whenever the route is called, e.g. to change what status then reports."""
        self._effects[(method.upper(), path)] = effect

    async def request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Record the call and return the next stubbed envelope."""
        key = (method.upper(), path.split("?", maxsplit=1)[0])
        self.calls.append(Call(key[0], path, body))
        if (effect := self._effects.get(key)) is not None:
            effect()
        if key == ("POST", "/api/tasks/query") and (error := query_error(body or {})) is not None:
            return {"success": False, "error": error}
        queue = self._stubs.get(key)
        if not queue:
            return {"success": False, "error": f"no stub for {key[0]} {path}"}
        return queue.pop(0) if len(queue) > 1 else queue[0]

    def calls_to(self, method: str, path: str) -> list[Call]:
        """Return the recorded calls for one route."""
        return [c for c in self.calls if (c.method, c.path.split("?")[0]) == (method.upper(), path)]


def sign(secret: str, body: bytes) -> str:
    """Return the `X-TaskNotes-Signature` value: hex HMAC-SHA256 of the body."""
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class WebhookSender:
    """Delivers TaskNotes-style signed webhooks to a handler under test."""

    def __init__(self, secret: str) -> None:
        self.secret = secret
        self._counter = 0

    def build(self, event: str, data: dict[str, Any]) -> tuple[bytes, dict[str, str]]:
        """Return the body bytes and headers for one delivery."""
        self._counter += 1
        envelope = {
            "event": event,
            "timestamp": "2026-01-05T09:00:00.000Z",
            "vault": {"name": "vault", "path": "/vault"},
            "data": data,
        }
        body = json.dumps(envelope, separators=(",", ":")).encode()
        headers = {
            "X-TaskNotes-Event": event,
            "X-TaskNotes-Signature": sign(self.secret, body),
            "X-TaskNotes-Delivery-ID": f"delivery-{self._counter}",
        }
        return body, headers

    async def deliver[T](
        self,
        handler: Callable[[bytes, dict[str, str]], Awaitable[T]],
        event: str,
        data: dict[str, Any],
    ) -> T:
        """Build a delivery and pass it to `handler`, returning its result."""
        body, headers = self.build(event, data)
        return await handler(body, headers)
