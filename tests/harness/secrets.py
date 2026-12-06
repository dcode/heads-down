"""An in-memory secrets provider standing in for the keychain."""

from dataclasses import dataclass, field

from heads_down.config import MQTT_PASSWORD_KEY, TASKNOTES_TOKEN_KEY


@dataclass
class FakeSecrets:
    """Secrets by entry name; `get` returns None for an entry that does not exist."""

    values: dict[str, str] = field(default_factory=dict)

    @classmethod
    def full(cls) -> FakeSecrets:
        """Return a provider holding every secret the Bridge needs, with fake values."""
        return cls({MQTT_PASSWORD_KEY: "fake-mqtt-password", TASKNOTES_TOKEN_KEY: "fake-token"})

    def get(self, name: str) -> str | None:
        """Return the secret called `name`, or None."""
        return self.values.get(name)
