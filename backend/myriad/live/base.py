"""What a connector must declare. Each one is a file in `connectors`, and is found by itself."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import ClassVar, Literal

from pydantic import BaseModel

from ..db.store import Settings
from .net import Origin, Response


@dataclass(frozen=True)
class Request:
    """Exactly what is sent. The same object is shown to the user and used for the request."""

    url: str
    headers: dict[str, str] = field(default_factory=dict)
    allowed: Origin | None = None  # a local address that the user has allowed
    # Which part of the answer is used, if the same request can be asked for different parts.
    part: str = ""


class Connector(ABC):
    name: ClassVar[str]  # also the key of its texts in the translation files
    kind: ClassVar[Literal["search", "page", "rate", "weather", "statistic", "custom"]]
    description: ClassVar[str]
    sends: ClassVar[str]
    Input: ClassVar[type[BaseModel]]
    Output: ClassVar[type[BaseModel]]
    needs_key: ClassVar[bool] = False
    seconds_between: ClassVar[float]  # between two requests
    fresh_seconds: ClassVar[int]  # how long an answer is used again
    # Some terms do not allow that answers are stored. Those stay in memory only.
    may_store: ClassVar[bool] = True
    attribution: ClassVar[str]
    terms_url: ClassVar[str | None]
    # A helper, such as one that finds where a place is. The source it belongs to is listed instead.
    helper: ClassVar[bool] = False

    @abstractmethod
    def request(self, wanted, settings: Settings, key: str | None) -> Request: ...

    @abstractmethod
    def read(self, response: Response) -> BaseModel:
        """Raises ValueError, KeyError or TypeError if the answer does not look as expected."""

    def answer(self, response: Response, wanted, settings: Settings) -> BaseModel:
        """What is kept of an answer, for sources where that depends on what was wanted."""
        return self.read(response)

    def key_name(self, wanted, settings: Settings) -> str | None:
        """What its key is called in the keychain. None if this request needs no key."""
        return self.name if self.needs_key else None

    def ready(self, settings: Settings) -> bool:
        """Whether the user has filled in what it needs, apart from a key."""
        return True

    def refused(self, status: int) -> str | None:
        """The code of a problem that a status means for this source in particular."""
        return None


def connectors() -> dict[str, Connector]:
    """Every connector in the folder."""
    import importlib
    import pkgutil

    from . import connectors as folder

    found = {}
    for module in pkgutil.iter_modules(folder.__path__, f"{folder.__name__}."):
        for value in vars(importlib.import_module(module.name)).values():
            if isinstance(value, type) and issubclass(value, Connector) and "name" in vars(value):
                found[value.name] = value()
    return found
