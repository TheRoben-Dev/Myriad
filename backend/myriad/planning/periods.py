"""Reads periods in text: the time that the user gives a goal, and how long a step says that it goes on."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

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


@dataclass(frozen=True)
class Period:
    text: str  # as the user wrote it, such as "inom ett halvår"
    amount: float
    unit: Literal["days", "weeks", "months", "years"]
    limit: bool  # "within" and "inom" always set a limit. "in" and "om" can mean other things.


_COUPLE = r"(?:(?:an?\s+)?couple(?:\s+of)?|(?:ett\s+)?par)"
_COUNT = (
    rf"(?:\d+(?:[.,]\d+)?|{_COUPLE}|{'|'.join(w for w, n in _WORDS.items() if 1 <= n <= 90)}|an?)"
)
_HALF = r"(?:half|halvt?)"
_LIMIT = re.compile(
    rf"\b(within|inom|in|om|på|under)\s+"
    rf"(?:(?:about|around|at most|ungefär|cirka|högst|loppet av|the|de|det|den)\s+)*"
    rf"(next\s+|coming\s+|närmaste\s+|kommande\s+)?"
    rf"(?:({_COUNT})(\s+(?:and|och)\s+(?:an?|en|ett)\s+{_HALF})?\s+)?"
    rf"({_HALF}\s+(?:an?\s+)?)?"
    rf"(days?|dag(?:ar|arna|en)?|weeks?|veck(?:a|an|or|orna)|months?|månad(?:en|er|erna)?|"
    rf"halvår(?:et|en)?|quarters?|kvartal(?:et|en)?|years?|år(?:et|en)?)\b(\s+and\s+a\s+half\b)?"
    # Measured from something else than today, or more than what is read here.
    rf"(?!\s+(?:of|after|before|efter|före|innan|(?:and|och)\s+(?:{_COUNT}|{_HALF}))\b)",
    re.IGNORECASE,
)
_LIMIT_UNITS = [
    ("halvår", 6, "months"), ("quarter", 3, "months"), ("kvartal", 3, "months"),
    ("day", 1, "days"), ("dag", 1, "days"), ("week", 1, "weeks"), ("veck", 1, "weeks"),
    ("month", 1, "months"), ("månad", 1, "months"), ("year", 1, "years"), ("år", 1, "years"),
]  # fmt: skip


def periods_in(text: str) -> list[Period]:
    """The times from today that the text names. Half a year is six months."""
    found = []
    for match in _LIMIT.finditer(text):
        lead, coming, count, and_half, half, word, half_after = match.groups()
        if not (coming or count or half):
            continue  # "inom året" is this year, not a year from today
        if not count or count.lower() in ("a", "an"):
            amount = 1.0
        elif re.fullmatch(_COUPLE, count, re.IGNORECASE):
            amount = 2.0
        else:
            amount = max(numbers_in(count) - {0.5}) if count[0].isalpha() else float(
                count.replace(",", ".")
            )  # fmt: skip
        amount = 0.5 if half else amount + 0.5 if and_half or half_after else amount
        each, unit = next((n, u) for w, n, u in _LIMIT_UNITS if word.lower().startswith(w))
        amount *= each
        if unit == "years" and amount % 1:
            amount, unit = amount * 12, "months"
        found.append(Period(match[0], amount, unit, lead.lower() in ("within", "inom")))
    return found


_MONTH_NAMES = (
    "january|januari", "february|februari", "march|mars", "april", "may|maj", "june|juni",
    "july|juli", "august|augusti", "september", "october|oktober", "november", "december",
)  # fmt: skip
# A time of its own beside the age. "May" alone is also a verb, and "vår" also means our.
_WHEN = re.compile(
    rf"\b(?:19|20)\d\d\b|\b\d{{1,2}}[./]\d{{1,2}}\b|"
    rf"\b(?:{'|'.join(n for n in _MONTH_NAMES if n != 'may|maj')}|maj)\b|"
    r"\b(?:in|by|next|this|of|\d{1,2}(?:st|nd|rd|th)?)\s+may\b|\bmay\s+\d|"
    r"\b(?:summer|autumn|fall|winter|sommar(?:en)?|höst(?:en)?|vinter(?:n)?|våren)\b|"
    r"\b(?:in|by|next|this)\s+(?:the\s+)?spring\b|\bi vår\b|"
    r"\b(?:next|this|nästa)\s+(?:year|month|week|år|månad|vecka)\b|\bi år\b|"
    r"\b(?:today|tomorrow|idag|i dag|imorgon|i morgon)\b",
    re.IGNORECASE,
)
_AGE = re.compile(
    r"\b(?:(?:innan|before|by the time|när|when)\s+(?:\w+\s+){0,2})?(?:fyller|turn(?:s|ing)?)\s+\d{2}\b",
    re.IGNORECASE,
)
_AGE_NOW = re.compile(
    r"\b(?:i'?m|i am|jag är|aged?|born|född)\s+(?:\w+\s+)?\d{2}|\d{2}\s*(?:years old|år gammal)",
    re.IGNORECASE,
)


def unknown_birthday(text: str) -> str | None:
    """A time that depends on how old someone is, such as "before I turn 40", when neither the age now nor
    the date is in the text."""
    match = _AGE.search(text)
    if not match or _AGE_NOW.search(text) or _WHEN.search(text):
        return None
    return match[0]


_END = re.compile(
    r"\b(?:end(?:s|ing)?|over|last|today|tonight|this|slut(?:et|ar)?|sista|idag|i dag|ikväll|denna)\b",
    re.IGNORECASE,
)


def next_month_like(text: str, deadline: date | None, today: date) -> date | None:
    """The deadline for "by December" that is written on the last day of December: a year later. None if
    the deadline is right."""
    if deadline != today or _first(today, 1) - timedelta(days=1) != today or _END.search(text):
        return None
    name = _MONTH_NAMES[today.month - 1]
    # With a day or a year beside it, the user means a date.
    if not re.search(rf"(?<!\d\s)\b(?:{name})\b(?!\s+\d)", text, re.IGNORECASE):
        return None
    return _first(today, 13) - timedelta(days=1)


def time_given(text: str, limits: Iterable[str]) -> Period | None:
    """How long the user gives the goal. `limits` are the limits that the model found in the text."""
    limits = " ".join(limits).lower()
    for period in periods_in(text):
        # A few days is often how fast something has to go each time, as in "answer within two days".
        short = period.unit == "days" and period.amount < 7
        if not short and (period.limit or period.text.lower() in limits):
            return period
    return None


# The first month of each season in the north.
_SEASONS = {"winter": 12, "vinter": 12, "spring": 3, "vår": 3, "summer": 6, "sommar": 6, "autumn": 9,
            "fall": 9, "höst": 9}  # fmt: skip
_BEFORE_SEASON = re.compile(
    r"\b(before|innan|före|inför|by|until|till)\s+(?:the\s+)?(winter|spring|summer|autumn|fall|"
    r"vinter|vår(?=en)|sommar|höst)(?:n|en)?\b",  # "vår" alone also means our
    re.IGNORECASE,
)


def _first(day: date, months: int) -> date:
    """The first of the month that many months later."""
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, 1)


def next_season(text: str, deadline: date | None, today: date) -> date | None:
    """The deadline for something "before winter" that is written during the winter: the next one. None
    if the deadline is right. One outside the season is left alone, also because the south differs."""
    match = _BEFORE_SEASON.search(text)
    if not match or not deadline:
        return None
    month = _SEASONS[match[2].lower()]
    start = date(today.year if today.month >= month else today.year - 1, month, 1)
    if (today.year - start.year) * 12 + today.month - month >= 3:
        return None  # it is not that season now
    end = _first(start, 3)
    if deadline >= end:
        return None
    following = start.replace(year=start.year + 1)
    if match[1].lower() in ("before", "innan", "före", "inför"):
        return following - timedelta(days=1)
    return _first(following, 3) - timedelta(days=1)
