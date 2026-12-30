"""Keeps the user's private details out of what is sent to a search service.

The model is told to leave them out, but only code can be relied on. These checks refuse a query. A
query that the user has written or changed is their own choice and is sent as it is.
"""

import os
import re
import sys
from collections.abc import Iterable

from ..config.live import QUERY_WORDS_MAX
from .numbers import numbers_in
from .schemas import Fact
from .units import amount

_ADDRESS = re.compile(r"\S+@\S+|\bhttps?:|\bwww\.|(?<!\w)@\w+", re.IGNORECASE)
_LONG_NUMBER = re.compile(r"\d(?:[ \-./]?\d){6,}")  # phone, account and personal identity numbers
_SAME_WORDS = 5  # in a row, that also stand in the user's own text


def owner_names() -> set[str]:
    """The name of the person whose computer this is."""
    if sys.platform == "win32":
        return set()
    import pwd

    try:
        account = pwd.getpwuid(os.getuid())
    except KeyError:
        return set()
    words = re.findall(r"\w+", f"{account.pw_gecos} {account.pw_name}".casefold())
    return {w for w in words if len(w) > 2 and w not in ("root", "user", "admin", "runner")}


def _runs(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"\w+", text.casefold())
    return {tuple(words[n : n + _SAME_WORDS]) for n in range(len(words) - _SAME_WORDS + 1)}


def _is_private(fact: Fact) -> bool:
    """Numbers the user has given. "A marathon in under 4 hours" may be searched for, but not what
    someone earns or owns."""
    if fact.source == "web" or not isinstance(fact.value, int | float):
        return False
    if fact.source != "goal":
        return True
    money = any(len(d) == 3 for d in amount(1, fact.unit).dimensions)
    return money or abs(fact.value) >= 1000


def private_details(
    query: str,
    facts: list[Fact],
    year: int,
    files: Iterable[str] = (),
    names: set[str] | None = None,
) -> list[str]:
    """What is wrong with a query, for the model to correct. It is never shown or logged."""
    problems = []
    if len(query.split()) > QUERY_WORDS_MAX:
        problems.append(f"A query may have at most {QUERY_WORDS_MAX} words")
    if _ADDRESS.search(query) or _LONG_NUMBER.search(query):
        problems.append("Remove addresses, account names and long numbers from the query")
    years = {float(y) for y in range(year - 5, year + 11)}
    secret = {float(f.value) for f in facts if _is_private(f)}
    secret |= {n for f in facts if f.source != "web" and isinstance(f.value, str)
               for n in numbers_in(f.value)}  # fmt: skip
    written = numbers_in(" ".join(re.findall(r"[\d.,\u00a0 ]*\d(?:\s?(?:k|m|tkr|mkr)\b)?", query)))
    if (secret - years) & written:
        problems.append("Remove the user's own numbers from the query")
    words = set(re.findall(r"\w+", query.casefold()))
    if words & (owner_names() if names is None else names):
        problems.append("Remove the user's name from the query")
    own = [f.value for f in facts if f.source != "web" and isinstance(f.value, str)]
    own += [
        f.evidence.quote for f in facts if f.source == "file" and f.evidence and f.evidence.quote
    ]
    own += [re.sub(r"\.\w+$", "", name).replace("_", " ") for name in files]
    if _runs(query) & {run for text in own for run in _runs(text)}:
        problems.append("Write the query in general words, not in the user's own")
    return problems
