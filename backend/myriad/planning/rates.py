"""Published rates: how often something happens to others. They come from facts with a source and from
a short list that ships with Myriad. The model only says what a rate is about and how well it fits."""

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..config.estimates import RATE_WIDENING
from .numbers import share_in
from .schemas import BaseRate, Fact, Likelihood, RateMatch, Understanding

FILE = Path(__file__).parent.parent / "config" / "base_rates.json"
CANDIDATES_MAX = 8
_MONEY = re.compile(
    r"\b(?:budget|cost|money|price|afford|kostnad|kosta|pengar|pris|råd\b)", re.IGNORECASE
)


class ListedRate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    low: float = Field(ge=0, le=1)
    high: float = Field(ge=0, le=1)
    # Whether the number is those for whom it went well. Decides which way round a risk is.
    counts: Literal["success", "failure"]
    kind: str | None = None
    way: list[str] = []
    risk: list[list[str]] = []
    words: list[list[str]] = Field(min_length=1)
    what: dict[str, str]
    population: dict[str, str]
    period: dict[str, str]
    name: str
    published: str
    url: str = Field(pattern=r"^https://")
    checked: str

    def fits(self, words: set[str]) -> bool:
        return all(any(w.startswith(tuple(group)) for w in words) for group in self.words)


@lru_cache(maxsize=1)
def listed_rates() -> list[ListedRate]:
    return [ListedRate(**r) for r in json.loads(FILE.read_text(encoding="utf-8"))["rates"]]


@dataclass(frozen=True)
class Candidate:
    """For a fact, the model reads from the quote who was studied and when."""

    ref: str
    what: str
    low: float
    high: float
    source: str
    url: str | None
    published: str | None
    quote: str | None = None
    population: str | None = None
    period: str | None = None
    counts: Literal["success", "failure"] | None = None  # None if only the quote says it
    kind: str | None = None
    way: tuple[str, ...] = ()
    risk: tuple[tuple[str, ...], ...] = ()

    def is_about(self, risk: str) -> bool:
        """Whether a listed figure counts this very risk. Risks about money mention tests and courses too."""

        def has(word: str) -> bool:
            start = "" if word.startswith("*") else r"\b"
            return bool(re.search(start + re.escape(word.lstrip("*")), risk, re.IGNORECASE))

        if not self.risk or _MONEY.search(risk):
            return False
        return all(any(has(word) for word in group) for group in self.risk)


def candidates(understanding: Understanding, facts: list[Fact], language: str) -> list[Candidate]:
    found = []
    for fact in facts:
        about = fact.evidence
        if fact.status != "known" or fact.source not in ("web", "file") or not about:
            continue
        if not about.quote or not (share := share_in(about.quote)):
            continue
        # The number itself must be the share, and not another one in the same sentence.
        if isinstance(fact.value, int | float) and not any(
            abs(fact.value - end * 100) < 1e-6 for end in share
        ):
            continue
        online = about.online
        found.append(
            Candidate(
                ref=fact.ref,
                what=fact.label,
                low=share[0],
                high=share[1],
                source=about.file,
                url=online.url if online else None,
                published=online.observed.isoformat() if online and online.observed else None,
                quote=about.quote,
            )
        )
    texts = [understanding.target, *understanding.success, *understanding.options]
    words = set(re.findall(r"\w+", " ".join(texts).lower()))
    for n, rate in enumerate((r for r in listed_rates() if r.fits(words)), 1):
        found.append(
            Candidate(
                ref=f"B{n}",
                what=rate.what[language],
                low=rate.low,
                high=rate.high,
                source=rate.name,
                url=rate.url,
                published=rate.published,
                population=rate.population[language],
                period=rate.period[language],
                counts=rate.counts,
                kind=rate.kind,
                way=tuple(rate.way),
                risk=tuple(tuple(group) for group in rate.risk),
            )
        )
    return found[:CANDIDATES_MAX]


def base_rate(match: RateMatch, rate: Candidate, of_goal: bool) -> BaseRate:
    opposite = match.share_of == "it_does_not_happen"
    if rate.counts:
        # Never left to the model: a pass rate was once shown as the risk of failing.
        opposite = (rate.counts == "success") != of_goal
    return BaseRate(
        what=rate.what,
        low=rate.low,
        high=rate.high,
        population=rate.population or match.population,
        period=rate.period or match.period,
        fit="close" if match.fit == "close" else "partly",
        difference=match.difference,
        name=rate.source,
        url=rate.url,
        published=rate.published,
        quote=rate.quote,
        opposite=opposite,
    )


def for_plan(chosen: Candidate, offered: list[Candidate], idea: str, steps: str) -> list[Candidate]:
    """The figures for how this plan does it, among those that count the same thing done in different
    ways. The model ties all of them to a risk. Both, if a way is only mentioned in a step."""
    alike = [c for c in offered if c.kind and c.kind == chosen.kind]
    if len(alike) < 2:
        return [chosen]

    def named(text: str) -> list[Candidate]:
        return [c for c in alike if any(word in text.lower() for word in c.way)]

    if main := named(idea):
        return main
    return alike if named(steps) else [c for c in alike if not c.way] or alike


def between(rates: list[BaseRate]) -> BaseRate:
    """One range from the lowest to the highest of figures of one kind."""
    first = rates[0]
    return first.model_copy(
        update={
            "what": " / ".join(dict.fromkeys(r.what for r in rates)),
            "low": min(r.low for r in rates),
            "high": max(r.high for r in rates),
        }
    )


def _odds(share: float, factor: float) -> float:
    share = min(max(share, 0.001), 0.999)
    odds = share / (1 - share) * factor
    return odds / (1 + odds)


def applied(rate: BaseRate) -> tuple[float, float]:
    """How often the thing itself happens, widened because the user is not those people."""
    low, high = (1 - rate.high, 1 - rate.low) if rate.opposite else (rate.low, rate.high)
    factor = RATE_WIDENING[rate.fit]
    return _odds(low, 1 / factor), _odds(high, factor)


def likelihood(rate: BaseRate) -> Likelihood:
    low, high = applied(rate)
    return Likelihood(low=low, high=high, source="base_rate", rate=rate)
