"""The keychain as a `SecretsProvider`, through the `keyring` library."""

import keyring

from heads_down.config import KEYCHAIN_SERVICE


class KeychainSecrets:
    """Reads secrets from the operating system keychain under the `heads-down` service."""

    def get(self, name: str) -> str | None:
        """Return the secret stored under `name`, or None if there is none."""
        return keyring.get_password(KEYCHAIN_SERVICE, name)
