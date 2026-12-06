"""The webhook listener, exercised over a real loopback socket (the one place that is worth it)."""

import asyncio
from collections.abc import Mapping

import pytest

from heads_down.webhook import listen_webhooks


async def exchange(port: int, raw: bytes) -> str:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(raw)
    await writer.drain()
    reply = await reader.read()
    writer.close()
    return reply.decode().split("\r\n")[0]


def post(body: bytes, headers: str = "") -> bytes:
    return (
        b"POST /webhook HTTP/1.1\r\nContent-Length: "
        + str(len(body)).encode()
        + b"\r\n"
        + headers.encode()
        + b"\r\n"
        + body
    )


async def test_a_post_reaches_the_handler_with_lowercased_headers_and_gets_its_status() -> None:
    seen: list[tuple[bytes, Mapping[str, str]]] = []

    async def handler(body: bytes, headers: Mapping[str, str]) -> int:
        seen.append((body, headers))
        return 200

    server_port = await _free_port()
    async with listen_webhooks("127.0.0.1", server_port, handler):
        reply = await exchange(server_port, post(b"{}", "X-TaskNotes-Signature: abc\r\n"))

    assert reply == "HTTP/1.1 200 OK"
    assert seen[0][0] == b"{}"
    assert seen[0][1]["x-tasknotes-signature"] == "abc"


async def _free_port() -> int:
    server = await asyncio.start_server(lambda *_: None, "127.0.0.1", 0)
    port: int = server.sockets[0].getsockname()[1]
    server.close()
    await server.wait_closed()
    return port


@pytest.mark.parametrize(
    ("raw", "status"),
    [
        (b"GET /webhook HTTP/1.1\r\n\r\n", "HTTP/1.1 405 Method Not Allowed"),
        (b"POST /webhook HTTP/1.1\r\n\r\n", "HTTP/1.1 400 Bad Request"),
        (b"POST /webhook HTTP/1.1\r\nContent-Length: 5\r\n\r\nab", "HTTP/1.1 400 Bad Request"),
        (b"POST /webhook HTTP/1.1\r\n", "HTTP/1.1 400 Bad Request"),
        (
            b"POST /webhook HTTP/1.1\r\nContent-Length: 99999999\r\n\r\n",
            "HTTP/1.1 413 Content Too Large",
        ),
    ],
)
async def test_malformed_requests_are_refused_without_reaching_the_handler(
    raw: bytes, status: str
) -> None:
    called = False

    async def handler(body: bytes, headers: Mapping[str, str]) -> int:
        nonlocal called
        called = True
        return 200

    port = await _free_port()
    async with listen_webhooks("127.0.0.1", port, handler):
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(raw)
        await writer.drain()
        writer.write_eof()
        reply = (await reader.read()).decode().split("\r\n")[0]
        writer.close()

    assert reply == status
    assert not called


async def test_a_handler_that_raises_answers_500_and_the_listener_keeps_serving() -> None:
    calls = 0

    async def handler(body: bytes, headers: Mapping[str, str]) -> int:
        nonlocal calls
        calls += 1
        if calls == 1:
            msg = "boom"
            raise RuntimeError(msg)
        return 200

    port = await _free_port()
    async with listen_webhooks("127.0.0.1", port, handler):
        first = await exchange(port, post(b"{}"))
        second = await exchange(port, post(b"{}"))

    assert first == "HTTP/1.1 500 Internal Server Error"
    assert second == "HTTP/1.1 200 OK"


async def test_a_silent_client_is_dropped_after_the_read_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("heads_down.webhook.READ_TIMEOUT_S", 0.05)

    async def handler(body: bytes, headers: Mapping[str, str]) -> int:
        return 200

    port = await _free_port()
    async with listen_webhooks("127.0.0.1", port, handler):
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        assert await reader.read() == b""
        writer.close()
