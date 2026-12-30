"""What Myriad needs from an inference engine. llama.cpp is the only one for now."""

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class Load:
    """How to load a model."""

    context: int
    gpu_layers: int | None  # None means all of them


@dataclass(frozen=True)
class Need:
    """Memory a load needs, in MiB."""

    gpu: int
    system: int

    @property
    def total(self) -> int:
        return self.gpu + self.system


@dataclass(frozen=True)
class Limits:
    """Memory this computer has, in MiB. `gpu` is 0 without a usable GPU."""

    gpu: int
    system: int
    unified: bool


@dataclass(frozen=True)
class Reply:
    text: str
    tokens: int
    tokens_per_second: float | None
    finished: bool  # False if the reply was cut off at the token limit


class EngineError(Exception):
    pass


class OutOfMemory(EngineError):
    pass


class Cancelled(Exception):
    """The user stopped the answer."""


class Session(Protocol):
    """One loaded model."""

    pid: int

    def alive(self) -> bool: ...

    def chat(
        self,
        messages: list[dict],
        *,
        max_tokens: int,
        schema: dict | None,
        temperature: float | None,
        cancelled: threading.Event | None,
    ) -> Reply: ...

    def close(self) -> None: ...


class InferenceBackend(Protocol):
    def gpu_memory(self) -> int: ...

    def estimate(self, model: Path, load: Load) -> Need: ...

    def start(self, model: Path, load: Load, cancelled) -> Session:
        """Loads a model and returns when it can answer. Raises OutOfMemory or EngineError."""
        ...
