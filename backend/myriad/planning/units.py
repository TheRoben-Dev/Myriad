"""Units of the user's numbers, so that code can refuse a calculation that mixes them up.

Every unit becomes a scale and a set of dimensions. `SEK per month` times the time left is SEK.
Hours and minutes of work are kept apart from calendar time, because three months until a deadline
is not three months of work.
"""

import re
from dataclasses import dataclass, field

_CALENDAR = {"day": 1, "dag": 1, "week": 7, "veck": 7, "month": 30.44, "månad": 30.44,
             "year": 365.25, "år": 365.25}  # fmt: skip
_WORK = {"minute": 1 / 60, "minut": 1 / 60, "min": 1 / 60, "hour": 1, "timm": 1, "timme": 1, "h": 1}
_SAME = {
    "kr": "sek", "krona": "sek", "kronor": "sek", "$": "usd", "dollar": "usd", "dollars": "usd",
    "€": "eur", "euro": "eur", "euros": "eur", "£": "gbp", "pound": "gbp", "pounds": "gbp",
    "kilometer": "km", "kilometers": "km", "kilometre": "km", "kilometres": "km",
    "kilo": "kg", "kilos": "kg", "kilogram": "kg", "kilograms": "kg",
}  # fmt: skip
_PERIOD = "day|week|month|year|dag|vecka|månad|år"
_PER = re.compile(
    rf"\s*/\s*|\s+per\s+|\s+(?:an?|each|every|i|om|varje)\s+(?=(?:{_PERIOD}))", re.IGNORECASE
)
_RATE = re.compile(
    r"\b(?:per|each|every|an?|varje|i|om)\s+"
    r"(day|week|month|year|dag|vecka|månad|år)(?:en|et|n)?\b|\b(daily|weekly|monthly|yearly)\b",
    re.IGNORECASE,
)
_ADVERBS = {"daily": "day", "weekly": "week", "monthly": "month", "yearly": "year"}


@dataclass(frozen=True)
class Amount:
    """A number in base units: days of calendar time, hours of work, or the unit itself."""

    value: float
    dimensions: dict[str, int] = field(default_factory=dict)

    def times(self, other: "Amount", sign: int = 1) -> "Amount":
        powers = dict(self.dimensions)
        for name, power in other.dimensions.items():
            powers[name] = powers.get(name, 0) + sign * power
        value = self.value * other.value if sign > 0 else self.value / other.value
        return Amount(value, {k: v for k, v in powers.items() if v})


def _single(word: str) -> tuple[float, str]:
    word = word.strip().lower()
    for names, dimension in ((_WORK, "hours"), (_CALENDAR, "days")):
        for name, scale in names.items():
            if word == name or (len(name) > 1 and re.fullmatch(rf"{name}\w{{0,3}}", word)):
                return scale, dimension
    return 1, _SAME.get(word, word)


def amount(value: float, unit: str | None) -> Amount:
    parts = _PER.split((unit or "").strip())
    scale, dimension = _single(parts[0])
    result = Amount(value * scale, {dimension: 1} if dimension else {})
    for part in parts[1:]:
        scale, dimension = _single(part)
        result = result.times(Amount(scale, {dimension: 1}), -1)
    return result


def is_calendar(unit: str | None) -> bool:
    return amount(1, unit).dimensions == {"days": 1}


def with_period(unit: str, question: str) -> str:
    """Adds `per month` when the question asks for a rate but the unit does not say so."""
    if "days" in amount(1, unit).dimensions or not (match := _RATE.search(question)):
        return unit
    period = (match[1] or _ADVERBS[match[2].lower()]).lower()
    return f"{unit} per {period}"


def without_period(unit: str) -> str:
    """`SEK per month` is counted in SEK, each month."""
    return _PER.split(unit.strip())[0] if period_of(unit) else unit


def period_of(unit: str | None) -> str | None:
    """The day, week, month or year in `SEK per month`."""
    for part in _PER.split((unit or "").strip())[1:]:
        scale, dimension = _single(part)
        if dimension == "days":
            return next(
                (p for p in ("day", "week", "month", "year") if _CALENDAR[p] == scale), None
            )
    return None
