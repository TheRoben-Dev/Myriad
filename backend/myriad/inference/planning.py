"""Decides how to load a model so that it fits in memory.

`attempts` lists the ways to load a model, best first. The first one that fits is used. If the
engine still runs out of memory, the next one is tried.

With separate graphics memory, layers move off the GPU first, then the context shrinks. On Apple
Silicon the GPU shares memory with everything else, so moving layers frees nothing and only the
context shrinks.
"""

from collections.abc import Callable, Iterator

from ..config.memory import CONTEXTS, GPU_MARGIN_MIB, GPU_SHARES, SYSTEM_RESERVE_MIB
from .base import Limits, Load, Need


def attempts(
    limits: Limits,
    layers: int | None,
    context_limit: int | None,
    *,
    context: int | None = None,
    gpu_layers: int | None = None,
) -> Iterator[Load]:
    """`context` and `gpu_layers` are the user's own choices. They are the starting point."""
    first = min(context or CONTEXTS[0], context_limit or CONTEXTS[0])
    contexts = [first, *(c for c in CONTEXTS if c < first)]
    if gpu_layers is not None:
        shares = [gpu_layers]
        if not limits.unified:
            shares += [n for s in GPU_SHARES if (n := int((layers or 0) * s)) < gpu_layers]
    elif limits.gpu == 0:
        shares = [0]
    elif limits.unified or not layers:
        shares = [None]
    else:
        shares = [None, *(int(layers * s) for s in GPU_SHARES if s < 1)]
    for size in contexts:
        for share in dict.fromkeys(shares):
            yield Load(context=size, gpu_layers=share)


def fits(need: Need, limits: Limits) -> bool:
    if need.gpu > 0 and need.gpu > limits.gpu - GPU_MARGIN_MIB:
        return False
    uses_system = need.total if limits.unified else need.system
    return uses_system <= limits.system - SYSTEM_RESERVE_MIB


def fitting(
    loads: Iterator[Load], limits: Limits, estimate: Callable[[Load], Need]
) -> Iterator[tuple[Load, Need]]:
    for load in loads:
        need = estimate(load)
        if fits(need, limits):
            yield load, need
