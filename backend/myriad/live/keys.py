"""API keys, kept by the keychain of the operating system and nowhere else."""

import sys

from ..models import ModelError

SERVICE = "dev.roben.myriad"


class Keys:
    def __init__(self, backend=None):
        self._given = backend

    def _backend(self):
        if self._given is None:
            if sys.platform == "darwin":
                # Named directly, because looking for it does not work in a packaged app.
                from keyring.backends.macOS import Keyring

                self._given = Keyring()
            else:
                import keyring

                self._given = keyring.get_keyring()
        return self._given

    def _use(self, action: str, *arguments):
        from keyring.errors import KeyringError, PasswordDeleteError

        try:
            return getattr(self._backend(), action)(SERVICE, *arguments)
        except PasswordDeleteError:
            return None  # it was gone already
        except (KeyringError, RuntimeError, ImportError) as error:
            # Without the message, which could contain the key.
            raise ModelError("no_keychain") from error

    def get(self, name: str) -> str | None:
        return self._use("get_password", name)

    def set(self, name: str, key: str) -> None:
        self._use("set_password", name, key)

    def remove(self, name: str) -> None:
        self._use("delete_password", name)
