"""The real MQTT client: `aiomqtt` over TLS with an explicit CA file.

`aiomqtt` wraps `paho-mqtt`; both are pure Python. The adapter only maps the Bridge's small
`MqttClient` protocol onto it. Tests replace `aiomqtt.Client`, so the suite never contacts a
real broker.
"""

import ssl
from dataclasses import dataclass
from typing import TYPE_CHECKING

import aiomqtt

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from heads_down.bridge import Will
    from heads_down.config import MqttConfig


@dataclass(frozen=True, slots=True)
class IncomingMessage:
    """A message received from the broker.

    Attributes:
        topic: The topic it arrived on.
        payload: The raw payload (empty when the broker sent none).
    """

    topic: str
    payload: bytes


class AioMqttClient:
    """Adapts `aiomqtt.Client` to the Bridge's `MqttClient` protocol."""

    def __init__(self, client: aiomqtt.Client) -> None:
        """Wrap an unconnected client."""
        self._client = client

    async def connect(self) -> None:
        """Connect to the broker."""
        await self._client.__aenter__()

    async def disconnect(self) -> None:
        """Disconnect cleanly."""
        await self._client.__aexit__(None, None, None)

    async def subscribe(self, topic_filter: str, qos: int = 0) -> None:
        """Subscribe to a topic filter."""
        await self._client.subscribe(topic_filter, qos=qos)

    async def publish(
        self, topic: str, payload: str, qos: int = 0, *, retain: bool = False
    ) -> None:
        """Publish a message."""
        await self._client.publish(topic, payload, qos=qos, retain=retain)

    async def messages(self) -> AsyncIterator[IncomingMessage]:
        """Yield each received message until the client disconnects."""
        async for message in self._client.messages:
            payload = message.payload
            yield IncomingMessage(
                str(message.topic), payload if isinstance(payload, bytes) else b""
            )


def build_client(config: MqttConfig, will: Will | None = None) -> AioMqttClient:
    """Build a TLS client with a persistent session and, optionally, a last will.

    Args:
        config: Broker settings; `ca_file` is the only trust anchor.
        will: The message the broker publishes if the connection is lost; a display has none.

    Returns:
        An unconnected client.
    """
    context = ssl.create_default_context(cafile=str(config.ca_file))
    return AioMqttClient(
        aiomqtt.Client(
            hostname=config.host,
            port=config.port,
            username=config.username,
            password=config.password,
            identifier=config.client_id,
            keepalive=config.keepalive_s,
            clean_session=False,
            tls_context=context,
            will=None
            if will is None
            else aiomqtt.Will(will.topic, will.payload, qos=will.qos, retain=will.retain),
        )
    )
