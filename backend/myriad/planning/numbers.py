"""Finds numbers in text, to check that the model did not make any up."""

import re
from collections.abc import Iterable

_WORDS = {
    "half": 0.5, "halv": 0.5, "halvt": 0.5,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30,
    "forty": 40, "fifty": 50, "sixty": 60, "ninety": 90, "hundred": 100, "thousand": 1000,
    "million": 1_000_000,
    "en": 1, "ett": 1, "två": 2, "tre": 3, "fyra": 4, "fem": 5, "sex": 6, "sju": 7, "åtta": 8,
    "nio": 9, "tio": 10, "elva": 11, "tolv": 12, "femton": 15, "tjugo": 20, "trettio": 30,
    "fyrtio": 40, "femtio": 50, "sextio": 60, "nittio": 90, "hundra": 100, "tusen": 1000,
    "miljon": 1_000_000,
}  # fmt: skip
_SCALES = {
    "k": 1e3, "thousand": 1e3, "tusen": 1e3, "tkr": 1e3,
    "m": 1e6, "mn": 1e6, "million": 1e6, "millions": 1e6, "miljon": 1e6, "miljoner": 1e6,
    "mkr": 1e6, "hundred": 100, "hundra": 100,
}  # fmt: skip
_SPACE = r"[^\S\r\n]"  # any kind of space, also the thin ones that models like to write
_NUMBER = re.compile(rf"\d{{1,3}}(?:{_SPACE}\d{{3}})+(?!\d)(?:[.,]\d+)?|\d+(?:[.,]\d+)*")
_PERCENT = re.compile(
    rf"(?:\d+(?:[.,]\d+)?|\b(?:{'|'.join(_WORDS)})){_SPACE}?(?:%|percent|per cent|procent)",
    re.IGNORECASE,
)


def _readings(token: str) -> set[float]:
    """`1,500` can mean 1500 or 1.5 depending on the language, so both count."""
    token = re.sub(_SPACE, "", token)
    found = set()
    if re.fullmatch(r"\d+(?:[.,]\d{3})+", token):
        found.add(float(re.sub(r"[.,]", "", token)))
    if re.fullmatch(r"\d+(?:[.,]\d+)?", token):
        found.add(float(token.replace(",", ".")))
    return found or {float(part) for part in re.split(r"[.,]", token)}


def numbers_in(text: str) -> set[float]:
    """Every number the text can be read as, with words such as `four` and `100k`."""
    found: set[float] = set()
    for match in _NUMBER.finditer(text):
        values = _readings(match[0])
        found |= values
        if scale := re.match(rf"{_SPACE}?([a-zåäö]+)", text[match.end() :].lower()):
            found |= {v * _SCALES[scale[1]] for v in values if scale[1] in _SCALES}
    words = re.findall(r"[a-zåäö]+", text.lower())
    for word, after in zip(words, [*words[1:], ""], strict=False):
        if word in _WORDS:
            found.add(_WORDS[word])
            if after in _SCALES:
                found.add(_WORDS[word] * _SCALES[after])
    return found


def unsupported(text: str, allowed: Iterable[float]) -> list[str]:
    """Numbers in digits that are not among the allowed ones."""
    allowed = list(allowed)
    return [
        m[0]
        for m in _NUMBER.finditer(text)
        if not any(abs(v - a) < 1e-6 * max(1, abs(a)) for v in _readings(m[0]) for a in allowed)
    ]


def unsupported_words(text: str, allowed: Iterable[float]) -> list[str]:
    """Numbers in words, such as `five months`, that are not among the allowed ones. One and half are
    left out, because they are ordinary words in most sentences."""
    allowed, wrong = set(allowed), []
    words = re.findall(r"[a-zåäö]+", text.lower())
    n = 0
    while n < len(words):
        value, first = _WORDS.get(words[n], 0), words[n]
        after = _WORDS.get(words[n + 1], 0) if n + 1 < len(words) else 0
        n += 1
        if value <= 1:
            continue
        meant = {value}
        if 20 <= value <= 90 and 1 <= after <= 9:
            meant, n = {value + after}, n + 1  # twenty-five
        if n < len(words) and words[n] in _SCALES and len(words[n]) > 2:
            meant, n = {m * _SCALES[words[n]] for m in meant}, n + 1
        if not meant & allowed:
            wrong.append(first)
    return wrong


# 6:30 or 6.30, with seconds or without
_CLOCK = re.compile(r"(?<![\d.,:])(\d{1,3})([.:])([0-5]\d)(?:\2([0-5]\d))?(?![.,:]?\d)")
_WORK_WORD = re.compile(r"\s*(tim(?:mar|me|mes)?\b)|\s*(?:h|hours?|hrs?|min\w*)\b", re.IGNORECASE)


def clock_time(number: float, minutes: bool, text: str) -> tuple[float, bool] | None:
    """What a duration such as `6.30` is in hours, or in minutes if the unit is minutes, and whether
    that is certain. None if `number` is not written like that in the text."""
    elsewhere = numbers_in(_CLOCK.sub(" ", text))
    for match in _CLOCK.finditer(text):
        big, mark, small, last = match[1], match[2], match[3], match[4]
        value = int(big) + int(small) / 60 + int(last or 0) / 3600
        if last and minutes:
            value *= 60
        readings = {float(big), float(f"{big}.{small}"), value}
        if not any(abs(abs(number) - r) < 0.006 for r in readings) or abs(number) in elsewhere:
            continue
        if mark == "." and not last:
            if not int(big):
                return None  # 0.30 is a decimal
            unit = _WORK_WORD.match(text, match.end())
            if unit and not unit[1]:
                # "6.30 hours" can be either. Swedish writes decimals with a comma, so there it is a
                # clock.
                return float(f"{big}.{small}"), False
        return value, True
    return None


_A = _NUMBER.pattern
_CURRENCY = rf"(?:{_SPACE}?(?:[a-zåäö]+|[$€£%]|:-))?"
_RANGE = re.compile(
    rf"\b(?:between|from|at least|minimum(?: of)?|mellan|från|minst|lägst)\s+[$€£]?({_A}){_CURRENCY},?\s+"
    rf"(?:(?:up )?to|and|but|or|(?:upp )?till|och|men)\s+"
    rf"(?:(?:at most|no more than|a maximum of|maximum|högst|max|maximalt)\s+)?[$€£]?({_A})"
    rf"|(?<![\d./:–-])({_A}){_SPACE}?[–-]{_SPACE}?({_A})(?![\d/:–-])",
    re.IGNORECASE,
)


def is_end_of_range(number: float, text: str) -> bool:
    """Whether the number is only the lowest or the highest of a range, such as `500–900`."""
    for match in _RANGE.finditer(text):
        low, high = (_readings(part) for part in match.groups() if part)
        if min(low) < max(high) and abs(number) in low | high:
            return True
    return False


def percentages(text: str) -> list[str]:
    return [m[0] for m in _PERCENT.finditer(text)]
