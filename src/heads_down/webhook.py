"""A tiny HTTP listener that hands TaskNotes webhook deliveries to a handler.

Standard library only (ADR 0001). It understands just enough HTTP for one POST per connection:
the handler decides the status, and signature checking lives with the handler, not here.
"""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from http import HTTPStatus
from typing import Final

type WebhookHandler = Callable[[bytes, Mapping[str, str]], Awaitable[int]]

MAX_BODY_BYTES: Final = 1_000_000
READ_TIMEOUT_S: Final = 10


async def _read_request(reader: asyncio.StreamReader) -> tuple[bytes, dict[str, str]] | int:
    """Read one POST, returning its body and headers, or the HTTP status to refuse it with."""
    try:
        head = await reader.readuntil(b"\r\n\r\n")
    except asyncio.IncompleteReadError, asyncio.LimitOverrunError:
        return HTTPStatus.BAD_REQUEST
    lines = head.decode("latin-1").split("\r\n")
    if lines[0].split(" ")[0] != "POST":
        return HTTPStatus.METHOD_NOT_ALLOWED
    headers = {
        name.strip().lower(): value.strip()
        for name, _, value in (line.partition(":") for line in lines[1:] if line)
    }
    try:
        length = int(headers.get("content-length", ""))
    except ValueError:
        return HTTPStatus.BAD_REQUEST
    if not 0 <= length <= MAX_BODY_BYTES:
        return HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    try:
        return await reader.readexactly(length), headers
    except asyncio.IncompleteReadError:
        return HTTPStatus.BAD_REQUEST


async def _serve(
    handler: WebhookHandler, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> None:
    try:
        async with asyncio.timeout(READ_TIMEOUT_S):
            request = await _read_request(reader)
            if isinstance(request, int):
                status = request
            else:
                try:
                    status = await handler(*request)
                except Exception:  # noqa: BLE001 - a handler bug must answer 500, not drop the loop
                    status = HTTPStatus.INTERNAL_SERVER_ERROR
            phrase = HTTPStatus(status).phrase
            head = f"HTTP/1.1 {status} {phrase}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
            writer.write(head.encode())
            await writer.drain()
    except TimeoutError:
        pass
    finally:
        writer.close()


@asynccontextmanager
async def listen_webhooks(host: str, port: int, handler: WebhookHandler) -> AsyncGenerator[None]:
    """Serve webhook deliveries to `handler` while the context is open.

    Args:
        host: Address to bind; keep it on loopback, since TaskNotes runs on the same machine.
        port: TCP port.
        handler: Called with the body and headers of each POST; returns the HTTP status.

    Yields:
        Nothing; the server runs until the block exits.
    """
    server = await asyncio.start_server(lambda r, w: _serve(handler, r, w), host, port)
    async with server:
        yield
