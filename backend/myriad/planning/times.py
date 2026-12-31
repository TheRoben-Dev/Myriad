"""Compares times in words with the time that is left, as `compare` does with money.

A sentence such as "it takes 6 weeks, which exceeds your deadline of 51 days" has right numbers and a
wrong claim. Code converts both to days and says which one is longer.
"""

import re

from .numbers import _WORDS, numbers_in
from .schemas import Check, Fact
from .units import amount, is_calendar

_DAYS = {"day": 1, "dag": 1, "dyg": 1, "wee": 7, "vec": 7, "mon": 30.44, "mån": 30.44,
         "yea": 365.25, "år": 365.25}  # fmt: skip
_N = rf"(?:\d+(?:[.,]\d+)?|{'|'.join(w for w, n in _WORDS.items() if 1 <= n <= 90)})"
_TIME = re.compile(
    rf"(?<!every )(?<!each )(?<!var )(?<!varje )\b({_N})(?:\s*(?:-|–|to|till|or|eller)\s*({_N}))?[\s-]+"
    r"(days?|dag(?:ar|arna|ars|en)?|dygn|weeks?|veck(?:a|or|orna|ors|an)|months?|månad(?:er|erna|ers|en)?|"
    r"years?|år(?:et|en)?)\b",
    re.IGNORECASE,
)
# What means the time that is left, when no number stands beside it.
_LEFT = (
    r"(?:(?:the|your|this|that) )?(?:deadline|time (?:that is |you have )?left|remaining time)"
    r"|(?:din |den |tidens )?(?:deadline\w*|slutdatum\w*|tid(?:en)? som (?:är|finns) kvar|"
    r"återstående tid\w*|tidsgräns\w*)"
)
_VERY = r"(?:far |much |well |clearly |slightly |just |betydligt |mycket |något |klart |lite )?"
_IS = rf"(?:is|are|was|be|är|blir|vara|which|som|that|vilket|,)\s+{_VERY}"
# What stands between two times, and says that the first is longer, or that it is not.
_LONGER = (
    rf"exceed(?:s|ing)?|surpass(?:es)?|goes? (?:past|beyond)|överstiger|överskrider|"
    rf"(?:{_IS})?(?:longer|längre)\s+(?:than|än)|{_IS}(?:more|mer|över|over)(?:\s+(?:than|än))?|"
    rf"(?:{_IS})?(?:beyond|past|bortom|efter|after)|"
    rf"(?:{_IS})?(?:too (?:long|late|slow)|för (?:lång\w*|sen\w*|sent))(?:\s+(?:for|för))?|"
    r"(?:does not|do not|doesn't|don't|will not|won't|cannot|can't)\s+fit\s*(?:in(?:to|side)?|within|before)?|"
    r"(?:ryms|får plats|hinns|går) inte\s*(?:med )?(?:i|inom|innan|på|före)?"
)
_SHORTER = (
    rf"(?:{_IS})?(?:shorter|kortare)\s+(?:than|än)|{_IS}(?:less|mindre|under)(?:\s+(?:than|än))?|"
    rf"(?:{_IS})(?:well |väl |gott och väl )?(?:within|inom|before|innan|före|inside)|"
    r"fits?\s*(?:easily |well |comfortably )?(?:in(?:to|side)?|within|before)|"
    r"(?:ryms|får plats|hinns)\s*(?:med )?(?:lätt |väl |gott )?(?:i|inom|innan|på|före)"
)
_NOT = re.compile(r"\b(?:not|never|inte|aldrig)\b|n't\b", re.IGNORECASE)
_NEW_THOUGHT = re.compile(
    r"\b(?:and|but|while|if|unless|och|men|medan|om|så att|so that|because|eftersom)\b",
    re.IGNORECASE,
)
_CLAIM = re.compile(
    rf"(?P<longer>(?<!\w)(?:{_LONGER})(?!\w))|(?P<shorter>(?<!\w)(?:{_SHORTER})(?!\w))",
    re.IGNORECASE,
)
_LEFT_NEXT = re.compile(rf"\W*(?:{_LEFT})", re.IGNORECASE)
# All that may stand before the second time. "More than you have saved in 1 year" compares no times.
_FILLER = re.compile(
    rf"\W*(?:(?:{_LEFT}|of|the|your|only|about|just|at|in|is|which|remaining|available|på|om|de|din|dina|"
    r"bara|cirka|ungefär|som|är|återstående|tillgängliga)\W+)*",
    re.IGNORECASE,
)


def _span(match: re.Match) -> tuple[float, float]:
    scale = next(n for start, n in _DAYS.items() if match[3].lower().startswith(start))
    ends = [max(numbers_in(n)) if n[0].isalpha() else float(n.replace(",", "."))
            for n in (match[1], match[2] or match[1])]  # fmt: skip
    return min(ends) * scale, max(ends) * scale


def wrong_times(text: str, days_left: float | None) -> list[str]:
    """What a text says about which of two times is longer, when it is the other way round. Close ones
    are left alone, because a month is not an exact number of days."""
    problems = []
    for sentence in re.split(r"(?<=[.!?;])\s+", text):
        times = [*_TIME.finditer(sentence)]
        for n, first in enumerate(times):
            after = times[n + 1] if n + 1 < len(times) else None
            until = after.start() if after else len(sentence)
            between = sentence[first.end() : until]
            claim = _CLAIM.search(between)
            if not claim:
                continue
            # "Takes 9 weeks and fits within" is still about the same time.
            lead = re.sub(r"^\s*(?:and|och)\s*$", "", between[: claim.start()], flags=re.IGNORECASE)
            if _NEW_THOUGHT.search(lead):
                continue
            rest = between[claim.end() :]
            if after and _FILLER.fullmatch(rest):
                other, name = _span(after), after[0]
            elif days_left and _LEFT_NEXT.match(rest):
                other, name = (days_left, days_left), "the time left"
            else:
                continue
            longer = bool(claim["longer"])
            if _NOT.search(lead[-20:]):
                longer = not longer
            low, high = _span(first)
            wrong = high < other[0] * 0.95 if longer else low > other[1] * 1.05
            if wrong:
                said, is_ = ("shorter", high) if longer else ("longer", low)
                problems.append(
                    f'"{first[0]}" is {is_:.0f} days, and "{name}" is {other[0]:.0f} days. The first is '
                    f"{said}, so the sentence is wrong. Correct it or leave it out"
                )
    return problems


_WAIT = re.compile(
    r"\b(?:deliver\w*|shipping|lead time|waiting time|wait|processing time|handling time|production time|"
    r"leverans\w*|frakttid\w*|väntetid\w*|handläggningstid\w*|ledtid\w*|produktionstid\w*|"
    r"tillverkningstid\w*)\b",
    re.IGNORECASE,
)
_PRICE = re.compile(r"\b(?:cost|price|fee|kostnad\w*|pris\w*|avgift\w*)\b", re.IGNORECASE)


def _waiting_days(fact: Fact) -> float | None:
    """How long something takes at the most, if the fact says how long it is waited for."""
    about = f"{fact.label} {fact.name or ''}"
    if fact.status != "known" or not _WAIT.search(about) or _PRICE.search(about):
        return None
    if isinstance(fact.value, int | float):
        return amount(fact.value, fact.unit).value if is_calendar(fact.unit) else None
    match = _TIME.search(str(fact.value or ""))
    return _span(match)[1] if match else None


def waiting_check(facts: list[Fact], days_left: float | None) -> Check | None:
    """Whether what is waited for arrives in time. The quickest counts, since another shop can be
    slower. It is never hard, because there may be a way to get it sooner."""
    if days_left is None:
        return None
    found = [(days, f) for f in facts if (days := _waiting_days(f)) is not None]
    if not found:
        return None
    days, fact = min(found, key=lambda pair: pair[0])
    return Check(
        name=fact.label[:1].upper() + fact.label[1:],
        needed=days,
        available=days_left,
        needed_formula=fact.ref,
        available_formula="TIME_LEFT",
        unit="days",
        hard=False,
        met=days <= days_left,
    )
