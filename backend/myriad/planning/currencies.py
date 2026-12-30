"""Amounts in different currencies, which nobody may compare without a rate."""

import re
from datetime import date

from ..live.connectors.ecb import CURRENCIES
from .numbers import numbers_in
from .schemas import Fact, Understanding
from .units import amount

RATE_LABEL = {
    "en": "exchange rate from {base} to {quote}",
    "sv": "växelkurs från {base} till {quote}",
}
_FITS = re.compile(
    r"\b(?:cover|enough|afford|within|budget|exceed|sufficien|räck|täck|råd\b|inom\b|överskrid|tillräck)",
    re.IGNORECASE,
)


def _money(facts: list[Fact], currencies: set[str]) -> dict[str, set[float]]:
    """The user's amounts in each of the currencies."""
    found: dict[str, set[float]] = {}
    for f in facts:
        if f.status == "known" and isinstance(f.value, int | float):
            dimensions = amount(1, f.unit).dimensions
            names = {d.upper() for d in dimensions} & currencies
            if len(names) == 1:  # two of them is a rate
                found.setdefault(names.pop(), set()).add(abs(float(f.value)))
    return found


def foreign(unit: str, understanding: Understanding, facts: list[Fact], currency: str) -> list[str]:
    """Currencies in the unit of a new question that nobody has mentioned."""
    texts = [
        understanding.target, *understanding.constraints, *understanding.success,
        *understanding.options, *understanding.matters,
    ]  # fmt: skip
    for f in facts:
        texts += [f.label, f.unit or "", str(f.value or "")]
    said = " ".join(texts)
    mentioned = {c for c in CURRENCIES if re.search(rf"\b{c}\b", said, re.IGNORECASE)}
    signs = (("USD", r"\$|\bdollar"), ("EUR", r"€|\beuros?\b"), ("GBP", r"£|\b(?:pounds?|pund)\b"))
    mentioned |= {c for c, sign in signs if re.search(sign, said, re.IGNORECASE)}
    return sorted((set(re.findall(r"\b[A-Z]{3}\b", unit)) & CURRENCIES) - mentioned - {currency})


def is_cost_in(unit: str | None, currency: str) -> bool:
    """A total in this currency, such as `SEK` or `kr in total`. Not a price per month."""
    own, found = (amount(1, u).dimensions for u in (currency, (unit or "").partition(" ")[0]))
    whole = amount(1, unit).dimensions
    return len(own) == 1 and own == found and len(whole) == 1 and [*whole.values()] == [1]


def rates_needed(
    understanding: Understanding, facts: list[Fact], today: date
) -> list[tuple[str, str]]:
    """Pairs of currencies, for every amount that is not in the user's own currency."""
    own = (understanding.currency or "").upper()
    if own not in CURRENCIES:
        return []
    known = {
        f.unit
        for f in facts
        if f.evidence
        and f.evidence.online
        and f.evidence.place == "rate"
        and f.evidence.online.old_after > today
    }
    used = _money(facts, set(CURRENCIES)).keys() - {own}
    return [(c, own) for c in sorted(used) if f"{own} per {c}" not in known]


def rates_missing(
    understanding: Understanding, facts: list[Fact], *, only_users: bool = False
) -> list[tuple[str, str]]:
    """Pairs with amounts on both sides and no rate between them, not even one from the user. With `only_users`,
    prices from websites do not count."""
    own = (understanding.currency or "").upper()
    money = _money([f for f in facts if not only_users or f.source != "web"], set(CURRENCIES))
    if own not in money:
        return []
    known = [
        amount(1, f.unit).dimensions
        for f in facts
        if f.status == "known" and isinstance(f.value, int | float)
    ]
    return [
        (c, own)
        for c in sorted(money.keys() - {own})
        if {own.lower(): 1, c.lower(): -1} not in known
        and {own.lower(): -1, c.lower(): 1} not in known
    ]


def compares_without_rate(text: str, understanding: Understanding, facts: list[Fact]) -> bool:
    """Whether a sentence sets an amount in another currency against the user's own money."""
    missing = rates_missing(understanding, facts)
    if not missing:
        return False
    money = _money(facts, set(CURRENCIES))
    own = money[missing[0][1]]
    foreign = set().union(*(money[c] for c, _ in missing))
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        numbers = numbers_in(sentence)
        if numbers & foreign and (numbers & (own - foreign) or _FITS.search(sentence)):
            return True
    return False
