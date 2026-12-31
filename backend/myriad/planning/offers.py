"""Several offers for the same thing. If a plan takes a dearer one, the user must learn what for."""

import re

from .evidence import _PRICE_WORD, _SITE
from .schemas import Dearer, Fact
from .units import amount

_SMALL = {"the", "a", "an", "of", "for", "on", "at", "from", "in", "på", "för", "av", "hos", "från", "i",
          "en", "ett", "den", "det", "and", "och", "with", "med", "inkl", "inklusive", "including", "incl",
          "total", "totalt", "totala", "all", "allt", "hela", "whole"}  # fmt: skip
# A price for the parts is not one for the whole job, but both together are.
_WORK = {"work", "labour", "labor", "arbete", "arbetet", "arbets", "installation"}
_PARTS = {"material", "materials", "materialet", "parts", "delar"}
# A shorter name can also be another thing, such as a bag for a camera. Then the prices are far apart.
_FAR_APART = 3


def _seller(fact: Fact) -> str | None:
    """The website or the file that has the offer."""
    known = fact.evidence and _PRICE_WORD.search(f"{fact.label} {fact.name or ''}")
    return fact.evidence.file if known else None


def _thing(fact: Fact) -> set[str]:
    """What it is the price of, without the name of the shop."""
    text = _SITE.sub(" ", fact.label.lower())
    words = {w for w in re.findall(r"\w+", text) if w not in _SMALL and not _PRICE_WORD.search(w)}
    return words


def _same(one: Fact, other: Fact) -> bool:
    a, b = _thing(one), _thing(other)
    if _only_a_part(a) != _only_a_part(b):
        return False
    a, b = a - _WORK - _PARTS, b - _WORK - _PARTS
    if not a or not b:
        return a == b  # "price" alone on both is the same too
    if len(a & b) >= 0.6 * len(a | b):
        return True
    near = max(one.value, other.value) <= _FAR_APART * min(one.value, other.value)
    return near and len(a & b) >= 0.6 * min(len(a), len(b))


def _only_a_part(words: set[str]) -> str | None:
    work, parts = bool(words & _WORK), bool(words & _PARTS)
    return None if work == parts else "work" if work else "parts"


def dearer(ref: str | None, facts: list[Fact], payable: set[str]) -> Dearer | None:
    """The cheapest offer for the same thing from another seller, if the chosen one costs more."""
    chosen = next((f for f in facts if f.ref == ref and f.ref in payable), None)
    seller = chosen and _seller(chosen)
    if not seller:
        return None
    others = [
        f
        for f in facts
        if f.ref in payable
        and _seller(f) not in (None, seller)
        and amount(1, f.unit).dimensions == amount(1, chosen.unit).dimensions
        and f.value < chosen.value
        and _same(f, chosen)
    ]
    if not others:
        return None
    cheapest = min(others, key=lambda f: f.value)
    return Dearer(
        seller=seller, price=chosen.value, other=cheapest.evidence.file, other_price=cheapest.value,
        other_ref=cheapest.ref,
    )  # fmt: skip
