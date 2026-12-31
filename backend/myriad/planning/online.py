"""Looks things up for a goal: which rates are needed, and what approved lookups give."""

import logging
import re
import threading
from collections.abc import Callable
from datetime import UTC, datetime

from ..live.gateway import Fetched, Live
from ..models import ModelError
from .pipeline import Pipeline
from .schemas import Fact, Lookup, Sent, Understanding
from .sources import look_up, number_for

log = logging.getLogger("myriad.planning")

# The model failed and not the source, so the whole job stops with that error.
_MODEL_PROBLEMS = {
    "answer_failed", "bad_answer", "busy", "engine_failed", "engine_stopped", "file_missing",
    "no_model", "out_of_memory", "too_big",
}  # fmt: skip
_LINK = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)


def links_in(texts: list[str]) -> list[str]:
    """Addresses the user has written. They are the only ones read without a search."""
    found = [m[0].rstrip(".,;:!?)]}") for text in texts for m in _LINK.finditer(text)]
    return list(dict.fromkeys(found))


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
        home: str | None = None,
    ):
        """`save` stores a finished lookup with its facts, and returns all facts."""
        self._live, self._pipeline, self._understanding = live, pipeline, understanding
        self._language, self._cancelled, self._save = language, cancelled, save
        self._read: set[str] = set()
        self._home = home

    def __call__(self, lookups: list[Lookup], facts: list[Fact]) -> list[Fact]:
        for lookup in lookups:
            new = {"sent": [], "error": None, "language": self._language}
            done = lookup.model_copy(update=new)
            found: list[Fact] = []
            try:
                work = {"page": self._page, "search": self._search}.get(lookup.kind, self._figure)
                found = work(done, facts)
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
            if error.code not in (
                "offline",
                "bad_request",
                "bad_address",
                "key_missing",
                "source_removed",
            ):
                address = self._live.preview(source, wanted)["url"]
                now = datetime.now(UTC).isoformat()
                lookup.sent.append(Sent(url=address, at=now, cached=False, error=error.code))
            raise
        lookup.sent.append(Sent(url=got.url, at=got.fetched_at.isoformat(), cached=got.cached))
        return got

    def _figure(self, lookup: Lookup, facts: list[Fact]) -> list[Fact]:
        return [
            look_up(
                lookup,
                lambda source, wanted: self._fetch(lookup, source, wanted),
                number_for(lookup, facts),
                self._language,
                self._pipeline.today,
                self._home,
                self._live.custom,
            )
        ]

    def _page(self, lookup: Lookup, facts: list[Fact]) -> list[Fact]:
        return self._read_page(lookup, lookup.url or "", None, facts)

    def _search(self, lookup: Lookup, facts: list[Fact]) -> list[Fact]:
        name = self._live.search_name()
        if not name:
            raise ModelError("no_search")
        got = self._fetch(lookup, name, {"query": lookup.query})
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
            if any(f.status == "known" for f in found):
                break  # the next page is only for when this one did not help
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
