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
    return found | {day for _, day in _dates_in_words(text)}


_ORDINALS = [
    ("first", "första"), ("second", "andra"), ("third", "tredje"), ("fourth", "fjärde"),
    ("fifth", "femte"), ("sixth", "sjätte"), ("seventh", "sjunde"), ("eighth", "åttonde"),
    ("ninth", "nionde"), ("tenth", "tionde"), ("eleventh", "elfte"), ("twelfth", "tolfte"),
    ("thirteenth", "trettonde"), ("fourteenth", "fjortonde"), ("fifteenth", "femtonde"),
    ("sixteenth", "sextonde"), ("seventeenth", "sjuttonde"), ("eighteenth", "artonde"),
    ("nineteenth", "nittonde"), ("twentieth", "tjugonde"),
    *((f"twenty[- ]{en}", f"tjugo{sv}") for en, sv in (
        ("first", "första"), ("second", "andra"), ("third", "tredje"), ("fourth", "fjärde"),
        ("fifth", "femte"), ("sixth", "sjätte"), ("seventh", "sjunde"), ("eighth", "åttonde"),
        ("ninth", "nionde"))),
    ("thirtieth", "trettionde"), ("thirty[- ]first", "trettioförsta"),
]  # fmt: skip
_DAY = "|".join(f"(?P<d{n}>{en}|{sv})" for n, (en, sv) in enumerate(_ORDINALS, 1))
_MONTH = (
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december|"
    r"januari|februari|mars|maj|juni|juli|augusti|oktober)"
)
_DATES = [
    re.compile(rf"\b(?:{_DAY})\s+(?:of\s+)?{_MONTH}\b", re.IGNORECASE),
    re.compile(rf"\b{_MONTH}\s+(?:the\s+)?(?:{_DAY})\b", re.IGNORECASE),
]


def _dates_in_words(text: str) -> list[tuple[str, int]]:
    """Days such as `the thirteenth of March`. Other uses of first and second are ordinary words."""
    return [
        (m[0], int(next(name for name, day in m.groupdict().items() if day)[1:]))
        for pattern in _DATES
        for m in pattern.finditer(text)
    ]


def unsupported(text: str, allowed: Iterable[float]) -> list[str]:
    """Numbers in digits, and dates in words, that are not among the allowed ones."""
    allowed = list(allowed)
    return [words for words, day in _dates_in_words(text) if day not in allowed] + [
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


_N = _NUMBER.pattern
_AFTER = rf"(?:{_SPACE}?([a-zåäö]+|[$€£%]|:-))?"
_ABOUT = r"(?:(?:about|around|roughly|ungefär|cirka|ca\.?|runt)\s+)?[$€£]?"
_GAP = r"[^\d.!?;]{0,40}?"  # a few words in the same sentence
_RANGES = [
    # from 500 to 900, between about 500 and 900
    re.compile(
        rf"\b(?:between|from|mellan|från)\s+{_ABOUT}({_N}){_AFTER},?\s+"
        rf"(?:(?:up )?to|and|(?:upp )?till|och)\s+{_ABOUT}({_N}){_AFTER}",
        re.IGNORECASE,
    ),
    # at least 500 and at most 900, "som minst bli 500 kr och som högst 900 kr"
    re.compile(
        rf"\b(?:at least|no less than|minimum|minst|lägst)\b{_GAP}({_N}){_AFTER}{_GAP}"
        rf"\b(?:at most|no more than|up to|max\w*|högst|upp till)\b{_GAP}({_N}){_AFTER}",
        re.IGNORECASE,
    ),
    # 500–900
    re.compile(rf"(?<![\d./:–-])({_N})()\s?[–-]\s?({_N})(?![\d/:–-])()"),
]
_LINKS = {"and", "but", "to", "or", "och", "men", "till", "eller", "som", "up", "upp", "at"}
_KRONOR = {"kr", "krona", "kronor", "sek"}


def _same_unit(one: str | None, other: str | None) -> bool:
    """At least 4 weeks and at most 900 kr are two things. Units that are left out can be the same."""
    a, b = ((unit or "").lower() for unit in (one, other))
    if not a or not b or a in _LINKS or b in _LINKS:
        return True
    return a[:4] == b[:4] or {a, b} <= _KRONOR


def is_end_of_range(number: float, text: str) -> bool:
    """Whether the number is only the lowest or the highest of a range, such as `500–900`."""
    for pattern in _RANGES:
        for match in pattern.finditer(text):
            low, high = _readings(match[1]), _readings(match[3])
            fits = min(low) < max(high) and _same_unit(match[2], match[4])
            if fits and abs(number) in low | high:
                return True
    return False


def percentages(text: str) -> list[str]:
    return [m[0] for m in _PERCENT.finditer(text)]


_SHARE = re.compile(r"\b(\w+)\s+(?:out of|in|of|av|i|of every|av varje)\s+(\w+)\b", re.IGNORECASE)


def share_in(text: str) -> tuple[float, float] | None:
    """The one share that a text states, such as `35 %`, `20–30 %` or `3 of 10`, as the lowest and the
    highest from 0 to 1. None if there is none or more than one."""
    found: set[tuple[float, float]] = set()
    single = {min(numbers_in(p)) for p in percentages(text)}
    for pattern in _RANGES:
        for match in pattern.finditer(text):
            low, high = min(_readings(match[1])), min(_readings(match[3]))
            if low < high and high in single:
                found.add((low / 100, high / 100))
                single -= {low, high}
    found |= {(n / 100, n / 100) for n in single}
    if not found:
        for match in _SHARE.finditer(text):
            part, whole = numbers_in(match[1]), numbers_in(match[2])
            if len(part) == len(whole) == 1 and 0 < min(part) < min(whole):
                if 1900 <= min(whole) <= 2100:  # "5 in 2020" is a year
                    continue
                found.add((min(part) / min(whole),) * 2)
    if len(found) != 1 or not all(0 <= share <= 1 for share in next(iter(found))):
        return None
    return found.pop()
