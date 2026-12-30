"""Compares how long a step says that it goes on with the size that the model chose for it."""

import re

from ..config.estimates import DURATIONS
from .numbers import _WORDS, numbers_in

_DAYS = {"week": 7, "veck": 7, "month": 30, "måna": 30, "year": 365, "år": 365}
_NUMBER = rf"(?:\d+|{'|'.join(w for w, n in _WORDS.items() if 1 <= n <= 90)})"
_UNIT = r"(weeks?|months?|years?|veck(?:a|or)s?|månad(?:er)?s?|års?)"
# "for 24 weeks", "under minst 12 till 16 veckor", "a 24-week program", "ett 12-veckors program". Not
# "3 months of rent" or "twice a week".
_PERIOD = re.compile(
    rf"\b(?:for|over|during|throughout|under|i|över)\s+"
    rf"(?:(?:the|a|at|least|about|all|full|first|minst|ungefär|cirka|alla|de|första|{_NUMBER}|to|till|or|"
    rf"eller)[\s–-]+){{0,5}}?({_NUMBER})[\s-]+{_UNIT}\b|\b({_NUMBER})-{_UNIT}\b",
    re.IGNORECASE,
)


def too_short(text: str, duration: str) -> str | None:
    """The period in the text that is longer than the size allows, as it is written."""
    for match in _PERIOD.finditer(text):
        number, unit = match[1] or match[3], (match[2] or match[4]).lower()
        days = max(numbers_in(number)) * next(d for w, d in _DAYS.items() if unit.startswith(w))
        # A little less is fine: 26 weeks is about 6 months.
        if DURATIONS[duration][1] < days * 0.9:
            return match[0]
    return None
