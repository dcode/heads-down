"""An in-memory MQTT broker with retained messages, wills and persistent sessions."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Message:
    """One published message."""

    topic: str
    payload: bytes
    qos: int = 0
    retain: bool = False


def topic_matches(topic_filter: str, topic: str) -> bool:
    """Return whether an MQTT filter (with `+` and `#`) matches a topic."""
    want = topic_filter.split("/")
    have = topic.split("/")
    for index, part in enumerate(want):
        if part == "#":
            return True
        if index >= len(have) or part not in {"+", have[index]}:
            return False
    return len(want) == len(have)


@dataclass
class _Session:
    persistent: bool
    filters: dict[str, int] = field(default_factory=dict)
    pending: list[Message] = field(default_factory=list)
    client: FakeMqttClient | None = None


class InMemoryBroker:
    """Routes messages between `FakeMqttClient`s the way a real broker would."""

    def __init__(self) -> None:
        self.retained: dict[str, Message] = {}
        self.published: list[Message] = []
        self._sessions: dict[str, _Session] = {}

    def client(
        self, client_id: str, *, persistent: bool = False, will: Message | None = None
    ) -> FakeMqttClient:
        """Create a client; `persistent` keeps its subscriptions and QoS 1 backlog while away."""
        return FakeMqttClient(self, client_id, persistent=persistent, will=will)

    def _session(self, client_id: str, *, persistent: bool) -> _Session:
        session = self._sessions.get(client_id)
        if session is None or not persistent:
            session = _Session(persistent=persistent)
            self._sessions[client_id] = session
        return session

    def route(self, message: Message) -> None:
        """Retain (if asked) and deliver a message to every matching subscription."""
        self.published.append(message)
        if message.retain:
            if message.payload:
                self.retained[message.topic] = message
            else:
                self.retained.pop(message.topic, None)
        for session in self._sessions.values():
            granted = [
                qos for flt, qos in session.filters.items() if topic_matches(flt, message.topic)
            ]
            if not granted:
                continue
            delivered = Message(
                message.topic, message.payload, min(message.qos, max(granted)), retain=False
            )
            if session.client is not None:
                session.client.inbox.put_nowait(delivered)
            elif session.persistent and delivered.qos >= 1:
                session.pending.append(delivered)


class FakeMqttClient:
    """A client with the handful of operations the Bridge and a fake display need."""

    def __init__(
        self,
        broker: InMemoryBroker,
        client_id: str,
        *,
        persistent: bool,
        will: Message | None,
    ) -> None:
        self.client_id = client_id
        self.inbox: asyncio.Queue[Message] = asyncio.Queue()
        self._broker = broker
        self._persistent = persistent
        self._will = will
        self._session: _Session | None = None

    @property
    def connected(self) -> bool:
        """Whether the client is currently connected."""
        return self._session is not None and self._session.client is self

    async def connect(self) -> None:
        """Connect, resuming a persistent session and flushing its QoS 1 backlog."""
        self._session = self._broker._session(  # noqa: SLF001 - harness internals
            self.client_id, persistent=self._persistent
        )
        self._session.client = self
        for message in self._session.pending:
            self.inbox.put_nowait(message)
        self._session.pending.clear()

    async def disconnect(self) -> None:
        """Disconnect cleanly: the last will is discarded."""
        self._leave()

    async def drop(self) -> None:
        """Lose the connection uncleanly: the broker publishes the last will."""
        self._leave()
        if self._will is not None:
            self._broker.route(self._will)

    def _leave(self) -> None:
        if self._session is not None and self._session.client is self:
            self._session.client = None

    async def subscribe(self, topic_filter: str, qos: int = 0) -> None:
        """Subscribe, receiving any retained messages that match straight away."""
        assert self._session is not None, "connect first"
        self._session.filters[topic_filter] = qos
        for message in list(self._broker.retained.values()):
            if topic_matches(topic_filter, message.topic):
                self.inbox.put_nowait(
                    Message(message.topic, message.payload, min(message.qos, qos), retain=True)
                )

    async def publish(
        self, topic: str, payload: bytes | str, qos: int = 0, *, retain: bool = False
    ) -> None:
        """Publish a message through the broker."""
        assert self.connected, "connect first"
        data = payload.encode() if isinstance(payload, str) else payload
        self._broker.route(Message(topic, data, qos, retain=retain))

    async def messages(self) -> AsyncIterator[Message]:
        """Yield messages as they are delivered (what the Bridge consumes)."""
        while True:
            yield await self.inbox.get()

    def received(self) -> list[Message]:
        """Drain and return everything delivered so far, oldest first."""
        out: list[Message] = []
        while not self.inbox.empty():
            out.append(self.inbox.get_nowait())
        return out
