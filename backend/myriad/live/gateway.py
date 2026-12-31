"""Decides if something may be sent, sends it, and remembers the answer."""

import hashlib
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, ValidationError

from ..config.live import KEEP_DAYS
from ..db import Database
from ..db.store import CustomSource, Settings
from ..inference.base import Cancelled
from ..models import ModelError
from .base import Connector, connectors
from .keys import Keys
from .net import Net, Response, origin

log = logging.getLogger("myriad.live")

# A source that is down or slow may still have a usable older answer.
_TEMPORARY = {"site_slow", "site_unreachable", "site_busy", "site_down"}


@dataclass(frozen=True)
class Fetched:
    answer: BaseModel
    url: str  # what was asked for, without any key
    fetched_at: datetime
    cached: bool = False
    outdated: bool = False  # the source did not answer, so this is an older answer


class Live:
    def __init__(
        self,
        db: Database,
        settings: Callable[[], Settings],
        keys: Keys | None = None,
        net: Net | None = None,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self.db, self._settings, self._now = db, settings, now
        self.keys, self._net = keys or Keys(), net or Net()
        self.connectors: dict[str, Connector] = connectors()
        self._memory: dict[str, tuple[str, datetime]] = {}
        self._last: dict[str, float] = {}
        self._turns = {name: threading.Lock() for name in self.connectors}

    @property
    def mode(self) -> str:
        return self._settings().network

    @property
    def custom(self) -> list[CustomSource]:
        return self._settings().custom

    def search_name(self) -> str | None:
        """The search service that the user has set up, if it has all it needs."""
        settings = self._settings()
        chosen = self.connectors.get(settings.search or "")
        if not chosen or chosen.kind != "search" or not chosen.ready(settings):
            return None
        return None if chosen.needs_key and chosen.name not in settings.keys_saved else chosen.name

    def _request(self, name: str, wanted: dict, key: str | None = None):
        connector = self.connectors.get(name)
        if not connector:
            raise ModelError("unknown_source")
        try:
            given = connector.Input.model_validate(wanted)
        except ValidationError as error:
            raise ModelError("bad_request") from error
        return connector, given, connector.request(given, self._settings(), key)

    def preview(self, name: str, wanted: dict) -> dict:
        """What would be sent and to whom. Nothing is sent."""
        _, _, request = self._request(name, wanted)
        return {"url": request.url, "host": origin(request.url)[1]}

    def look(self, source, key: str | None) -> list:
        """Everything in the answer of a source of the user's own, so that they can choose a value from
        it. Nothing is kept."""
        from .connectors.custom import Custom, leaves, request_for

        if self.mode == "offline":
            raise ModelError("offline")
        request = request_for(source, key)
        return self._send(self.connectors[Custom.name], request, threading.Event(), leaves)

    def fetch(
        self,
        name: str,
        wanted: dict,
        cancelled: threading.Event | None = None,
        *,
        fresh: bool = False,
    ) -> Fetched:
        """`fresh` skips the answers that were kept."""
        # Read for every request, so that switching to offline takes effect at once.
        if self.mode == "offline":
            raise ModelError("offline")
        connector, given, request = self._request(name, wanted)
        # Without the key: the same question has the same answer.
        cache_key = hashlib.sha256(
            f"{name} {request.url} {request.part}".strip().encode()
        ).hexdigest()
        kept = self._kept(connector, cache_key)
        age = self._now() - kept[1] if kept else None
        if kept and not fresh and age < timedelta(seconds=connector.fresh_seconds):
            return Fetched(kept[0], request.url, kept[1], cached=True)
        shown = request.url  # without the key
        if key_name := connector.key_name(given, self._settings()):
            key = self.keys.get(key_name)
            if not key:
                raise ModelError("key_missing")
            _, _, request = self._request(name, wanted, key)
        try:
            answer = self._send(
                connector,
                request,
                cancelled or threading.Event(),
                lambda response: connector.answer(response, given, self._settings()),
            )
        except ModelError as error:
            if error.code in _TEMPORARY and kept and not fresh and age < timedelta(days=KEEP_DAYS):
                return Fetched(kept[0], request.url, kept[1], cached=True, outdated=True)
            raise
        now = self._now()
        self._keep(connector, cache_key, answer, now)
        return Fetched(answer, shown, now)

    def _send(
        self,
        connector: Connector,
        request,
        cancelled: threading.Event,
        read: Callable[[Response], BaseModel],
    ) -> BaseModel:
        host = origin(request.url)[1]
        with self._turns[connector.name]:
            for attempt in range(2):
                wait = self._last.get(connector.name, -1e9) + connector.seconds_between
                if cancelled.wait(max(0, wait - time.monotonic())):
                    raise Cancelled
                try:
                    response = self._net.get(request.url, request.headers, allowed=request.allowed)
                    code = self._problem(connector, response.status)
                except ModelError as error:
                    code = error.code
                    if code not in _TEMPORARY:
                        raise
                finally:
                    self._last[connector.name] = time.monotonic()
                # The source and the code, never what was asked for.
                log.info("%s: %s", connector.name, code or "ok")
                if not code:
                    break
                # A busy source is left alone. A lost connection is worth another try.
                if attempt or code not in ("site_unreachable", "site_down"):
                    raise ModelError(code, host)
        try:
            return read(response)
        except ModelError:
            raise
        except Exception as error:
            raise ModelError("site_bad_answer", host) from error

    @staticmethod
    def _problem(connector: Connector, status: int) -> str | None:
        if 200 <= status < 300:
            return None
        if own := connector.refused(status):
            return own
        if status == 429:
            return "site_busy"
        if status in (404, 410):
            return "page_gone"
        return "site_down" if status >= 500 else "site_refused"

    # Answers that are used again

    def _kept(self, connector: Connector, key: str) -> tuple[BaseModel, datetime] | None:
        if connector.may_store:
            with self.db.connect() as conn:
                row = conn.execute(
                    "SELECT content, fetched_at FROM live_cache WHERE key = ?", (key,)
                ).fetchone()
            found = row and (row[0], datetime.fromisoformat(row[1]))
        else:
            found = self._memory.get(key)
        if not found:
            return None
        try:
            return connector.Output.model_validate_json(found[0]), found[1]
        except ValidationError:
            return None  # written by another version

    def _keep(self, connector: Connector, key: str, answer: BaseModel, now: datetime) -> None:
        content = answer.model_dump_json()
        if not connector.may_store:
            old = now - timedelta(seconds=connector.fresh_seconds)
            self._memory = {k: v for k, v in self._memory.items() if v[1] > old}
            self._memory[key] = (content, now)
            return
        with self.db.connect() as conn:
            conn.execute(
                "DELETE FROM live_cache WHERE fetched_at < ?",
                ((now - timedelta(days=KEEP_DAYS)).isoformat(),),
            )
            conn.execute(
                "INSERT OR REPLACE INTO live_cache (key, source, content, fetched_at) "
                "VALUES (?, ?, ?, ?)",
                (key, connector.name, content, now.isoformat()),
            )
