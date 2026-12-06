"""Fakes that drive the Bridge boundary: broker, clock, TaskNotes, webhooks and a vault.

Nothing here touches a real service. Import the pieces from this package.
"""

from harness.broker import FakeMqttClient, InMemoryBroker, Message, topic_matches
from harness.clock import FakeClock
from harness.tasknotes import Call, FakeTaskNotes, WebhookSender
from harness.vault import TempVault

__all__ = [
    "Call",
    "FakeClock",
    "FakeMqttClient",
    "FakeTaskNotes",
    "InMemoryBroker",
    "Message",
    "TempVault",
    "WebhookSender",
    "topic_matches",
]
