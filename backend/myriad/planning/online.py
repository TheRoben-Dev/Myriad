"""Looks things up for a goal: which rates are needed, and what approved lookups give."""

import logging
import re
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from ..config.live import RATE_OLD_DAYS
from ..live.connectors.ecb import CURRENCIES
from ..live.gateway import Fetched, Live
from ..models import ModelError
from .pipeline import Pipeline
from .schemas import Evidence, Fact, Lookup, Online, Sent, Understanding
from .units import amount

log = logging.getLogger("myriad.planning")

# The model failed and not the source, so the whole job stops with that error.
_MODEL_PROBLEMS = {
    "answer_failed", "bad_answer", "busy", "engine_failed", "engine_stopped", "file_missing",
    "no_model", "out_of_memory", "too_big",
}  # fmt: skip
_LINK = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_RATE_LABEL = {
    "en": "exchange rate from {base} to {quote}",
    "sv": "växelkurs från {base} till {quote}",
}


def links_in(texts: list[str]) -> list[str]:
    """Addresses the user has written. They are the only ones read without a search."""
    found = [m[0].rstrip(".,;:!?)]}") for text in texts for m in _LINK.finditer(text)]
    return list(dict.fromkeys(found))


def rates_needed(
    understanding: Understanding, facts: list[Fact], today: date
) -> list[tuple[str, str]]:
    """Pairs of currencies, for every amount that is not in the user's own currency."""
    own = (understanding.currency or "").upper()
    if own not in CURRENCIES:
        return []
    used = {
        dimension.upper()
        for f in facts
        if f.status == "known" and isinstance(f.value, int | float)
        for dimension in amount(1, f.unit).dimensions
    }
    known = {
        f.unit
        for f in facts
        if f.evidence
        and f.evidence.online
        and f.evidence.place == "rate"
        and f.evidence.online.old_after > today
    }
    return [(c, own) for c in sorted(used & CURRENCIES - {own}) if f"{own} per {c}" not in known]


def rate_fact(lookup: Lookup, got: Fetched, number: int, language: str, today: date) -> Fact:
    base, quote = lookup.base or "", lookup.quote or ""
    old_after = got.answer.day + timedelta(days=RATE_OLD_DAYS)
    return Fact(
        number=number,
        source="web",
        # An old rate is shown to the user first.
        status="known" if today < old_after and not got.outdated else "unsure",
        label=_RATE_LABEL[language].format(base=base, quote=quote),
        input="number",
        unit=f"{quote} per {base}",
        value=got.answer.between(base, quote),
        evidence=Evidence(
            file_id="",
            file="European Central Bank",
            place="rate",
            where="",
            scanned=False,
            certain=True,
            file_changed_at=got.answer.day.isoformat(),
            found_at=got.fetched_at.isoformat(),
            online=Online(
                source="ecb",
                url=got.url,
                title="Euro foreign exchange reference rates",
                observed=got.answer.day,
                fetched_at=got.fetched_at.isoformat(),
                old_after=old_after,
            ),
        ),
    )


class LookingUp:
    """One round of approved lookups. Each one is saved when it is done, and one that fails does not
    stop the others."""

    def __init__(
        self,
        live: Live,
        pipeline: Pipeline,
        understanding: Understanding,
        language: str,
        cancelled: threading.Event,
        save: Callable[[Lookup, list[Fact]], list[Fact]],
    ):
        """`save` stores a finished lookup with its facts, and returns all facts."""
        self._live, self._pipeline, self._understanding = live, pipeline, understanding
        self._language, self._cancelled, self._save = language, cancelled, save
        self._read: set[str] = set()

    def __call__(self, lookups: list[Lookup], facts: list[Fact]) -> list[Fact]:
        for lookup in lookups:
            done = lookup.model_copy(update={"sent": [], "error": None})
            found: list[Fact] = []
            try:
                found = {"rate": self._rate, "page": self._page, "search": self._search}[
                    lookup.kind
                ](done, facts)
                done.status = "done"
            except ModelError as error:
                if error.code in _MODEL_PROBLEMS:
                    raise
                done.status, done.error = "failed", error.code
            done.found = len(found)
            facts = self._save(done, found)
        return facts

    def _fetch(self, lookup: Lookup, source: str, wanted: dict) -> Fetched:
        try:
            got = self._live.fetch(source, wanted, self._cancelled)
        except ModelError as error:
            if error.code not in ("offline", "bad_request", "bad_address", "key_missing"):
                address = self._live.preview(source, wanted)["url"]
                now = datetime.now(UTC).isoformat()
                lookup.sent.append(Sent(url=address, at=now, cached=False, error=error.code))
            raise
        lookup.sent.append(Sent(url=got.url, at=got.fetched_at.isoformat(), cached=got.cached))
        return got

    def _rate(self, lookup: Lookup, facts: list[Fact]) -> list[Fact]:
        got = self._fetch(lookup, "ecb", lookup.wanted)
        unit = f"{lookup.quote} per {lookup.base}"
        # A newer rate takes the place of the old one.
        before = next((f for f in facts if f.unit == unit and f.source == "web"), None)
        number = before.number if before else max((f.number for f in facts), default=0) + 1
        return [rate_fact(lookup, got, number, self._language, self._pipeline.today)]

    def _page(self, lookup: Lookup, facts: list[Fact]) -> list[Fact]:
        return self._read_page(lookup, lookup.url or "", None, facts)

    def _search(self, lookup: Lookup, facts: list[Fact]) -> list[Fact]:
        name = self._live.search_name()
        if not name:
            raise ModelError("no_search")
        got = self._fetch(lookup, name, lookup.wanted)
        results = [r for r in got.answer.results if r.url not in self._read]
        if not results:
            raise ModelError("nothing_found")
        wanted = f"{lookup.query}\n{lookup.reason or ''}".strip()
        picked = self._pipeline.pick_pages(lookup.query or "", lookup.reason, results)
        changed: dict[int, Fact] = {}
        for result in picked:
            try:
                found = self._read_page(lookup, result.url, wanted, facts)
            except ModelError as error:
                if error.code in _MODEL_PROBLEMS or error.code == "offline":
                    raise
                log.info("page: %s", error.code)
                continue
            changed |= {f.number: f for f in found}
            facts = list(({f.number: f for f in facts} | changed).values())
        if not changed:
            raise ModelError("nothing_found")
        return list(changed.values())

    def _read_page(
        self, lookup: Lookup, url: str, wanted: str | None, facts: list[Fact]
    ) -> list[Fact]:
        self._read.add(url)
        got = self._fetch(lookup, "page", {"url": url})
        return self._pipeline.read_page(
            self._understanding, facts, got.answer, got.answer.url, wanted, got.fetched_at
        )
