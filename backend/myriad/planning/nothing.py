"""Whether "if you do nothing" says more than that the goal is not reached."""

import re

from .schemas import Understanding

_NOT = re.compile(
    r"\b(?:not|never|no|won't|cannot|can't|without|fail\w*|remains?|stays?|unchanged|inte|aldrig|ej|ingen|"
    r"inget|inga|utan|förblir|oförändra\w*)\b",
    re.IGNORECASE,
)
_GOAL = re.compile(
    r"\b(?:goal|target|deadline|målet?|deadlinen)\b.*\b(?:reach|achiev|met\b|meet|complet|miss|uppnå|nå|klar)"
    r"|\b(?:reach|achiev|meet|miss|uppnå|når?)\w*\b.*\b(?:goal|target|deadline|målet?)\b",
    re.IGNORECASE,
)
_IF_NOT = re.compile(
    r"\bif you (?:do not|don't)\b|\bunless\b|\bom du inte\b|\bsåvida\b", re.IGNORECASE
)
_EMPTY = {"will", "that", "this", "have", "your", "the", "you", "and", "are", "not", "with", "from", "det",
          "kommer", "att", "och", "din", "ditt", "dina", "inte", "som", "ska", "för", "reach", "goal",
          "remain", "stay", "never", "without", "able", "aldrig", "utan"}  # fmt: skip


def _roots(text: str) -> set[str]:
    words = re.findall(r"[^\W\d_]{3,}", text.lower())
    return {w[:4] for w in words if w not in _EMPTY}


def adds_something(text: str, understanding: Understanding) -> bool:
    if _IF_NOT.search(text):
        # From real runs: "the rent will accumulate if you do not secure the lease". It does not.
        return False
    goal = _roots(" ".join([understanding.target, *understanding.success]))
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        if not _NOT.search(sentence) and not _GOAL.search(sentence):
            return True
        said = _roots(sentence)
        # "You will not run a marathon" only turns the goal around.
        if not _GOAL.search(sentence) and len(said - goal) > len(said) / 2:
            return True
    return False
