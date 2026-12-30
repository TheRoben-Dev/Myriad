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


def percentages(text: str) -> list[str]:
    return [m[0] for m in _PERCENT.finditer(text)]
