"""Watched values. While the app is open, their sources are asked again now and then. A value that reaches
the user's limit flags the plan. The plan itself is only made again when the user says so."""

import logging
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from ..config.live import WATCH_LOOK_SECONDS, WATCH_RETRY_MINUTES, WATCHES_MAX
from ..db import Database
from ..inference.base import Cancelled
from ..models import ModelError
from .planner import Planner
from .schemas import Fact, Lookup
from .sources import first_request, look_up, number_for

log = logging.getLogger("myriad.watching")

Metric = Literal["value", "low", "high", "rain", "wind"]
Side = Literal["above", "below"]
State = Literal["watching", "crossed", "kept", "ended"]


class NewWatch(BaseModel):
    fact: int
    metric: Metric = "value"
    side: Side
    threshold: float = Field(gt=-1e15, lt=1e15, allow_inf_nan=False)


class Watch(BaseModel):
    id: str
    project_id: str
    state: State
    lookup: Lookup  # how to ask for it again
    fact: Fact  # the newest answer
    metric: Metric
    side: Side
    threshold: float
    value: float
    planned: float  # what the plan was made with
    tried_at: datetime | None = None
    checked_at: datetime
    error: str | None = None

    @property
    def reached(self) -> bool:
        if self.side == "above":
            return self.value >= self.threshold
        return self.value <= self.threshold


def measure(fact: Fact, metric: Metric) -> float | None:
    """The one number to compare. For the weather, the worst of the days that are left."""
    if metric == "value":
        return float(fact.value) if isinstance(fact.value, int | float) else None
    online = fact.evidence.online if fact.evidence else None
    values = [v for d in (online.days if online else []) if (v := getattr(d, metric)) is not None]
    return (min if metric == "low" else max)(values) if values else None


class Watcher:
    def __init__(
        self,
        db: Database,
        planner: Planner,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        today: Callable[[], date] = date.today,
    ):
        self.db, self.planner, self._now, self._today = db, planner, now, today
        self.plans, self.live = planner.plans, planner.live
        # A check that is on its way must not undo what the user decides in the meantime.
        self._lock = threading.Lock()
        self._closing = threading.Event()
        self._thread: threading.Thread | None = None

    # Storage

    def watches(self, project_id: str | None = None) -> list[Watch]:
        where = "WHERE project_id = ?" if project_id else ""
        with self.db.connect() as conn:
            rows = conn.execute(
                f"SELECT content, state FROM watches {where} ORDER BY rowid",
                (project_id,) if project_id else (),
            ).fetchall()
        return [Watch.model_validate_json(r["content"]) for r in rows]

    def _find(self, project_id: str, watch_id: str) -> Watch:
        found = next((w for w in self.watches(project_id) if w.id == watch_id), None)
        if not found:
            raise ModelError("watch_gone")
        return found

    def _save(self, watch: Watch) -> None:
        with self.db.connect() as conn:
            # Only changes one that is still there, so a check cannot bring back a removed one.
            conn.execute(
                "UPDATE watches SET state = ?, content = ? WHERE id = ?",
                (watch.state, watch.model_dump_json(), watch.id),
            )

    # What the user does

    def add(self, project_id: str, new: NewWatch) -> Watch:
        """Adding one is the approval to ask its source again as long as it is watched."""
        fact = next((f for f in self.plans.facts(project_id) if f.number == new.fact), None)
        online = fact.evidence.online if fact and fact.evidence else None
        lookup = online and online.key and self._lookup(project_id, online.key)
        value = measure(fact, new.metric) if fact else None
        if not lookup or value is None or fact.status != "known":
            raise ModelError("watch_not_possible")
        now = self._now()
        watch = Watch(
            id=uuid.uuid4().hex,
            project_id=project_id,
            state="watching",
            lookup=lookup,
            fact=fact,
            value=value,
            planned=value,
            checked_at=datetime.fromisoformat(online.fetched_at),
            **new.model_dump(exclude={"fact"}),
        )
        if watch.reached:
            raise ModelError("watch_already")
        if lookup.until and lookup.until < now.astimezone().date():
            raise ModelError("day_passed")
        if len(self.watches(project_id)) >= WATCHES_MAX:
            raise ModelError("too_many_watches")
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO watches (id, project_id, state, content) VALUES (?, ?, ?, ?)",
                (watch.id, project_id, watch.state, watch.model_dump_json()),
            )
        return watch

    def _lookup(self, project_id: str, key: str) -> Lookup | None:
        """The latest one that gave this value."""
        found = [i for i in self.plans.lookups(project_id) if i.key == key and i.status == "done"]
        return found[-1] if found else None

    def remove(self, project_id: str, watch_id: str) -> None:
        with self._lock, self.db.connect() as conn:
            conn.execute(
                "DELETE FROM watches WHERE id = ? AND project_id = ?", (watch_id, project_id)
            )

    def _crossed(self, project_id: str) -> list[Watch]:
        found = [w for w in self.watches(project_id) if w.state == "crossed"]
        if not found:
            raise ModelError("watch_gone")
        return found

    def keep(self, project_id: str) -> None:
        """The plan stays as it is. The values are only news again after they have gone back."""
        with self._lock:
            for watch in self._crossed(project_id):
                self._save(watch.model_copy(update={"state": "kept"}))

    def use(self, project_id: str, language: str) -> None:
        """Makes the plan again with the newest values, and from then on watches for them to go back."""
        with self._lock:
            crossed = self._crossed(project_id)
            if self.planner.running_project:
                raise ModelError("already_planning")
            for watch in crossed:
                number = number_for(watch.lookup, self.plans.facts(project_id))
                fact = watch.fact.model_copy(update={"number": number, "status": "known"})
                self.plans.save_facts(project_id, [fact])
            self.planner.blockers.pop(project_id, None)
            self.planner.start(project_id, "plan", language, look_up="no")
            for watch in crossed:
                side = "below" if watch.side == "above" else "above"
                turned = watch.model_copy(update={"side": side, "planned": watch.value})
                # Exactly at the limit, both sides are reached.
                turned.state = "kept" if turned.reached else "watching"
                self._save(turned)

    def view(self, watch: Watch) -> dict:
        shown = watch.model_dump(mode="json", exclude={"fact", "lookup", "project_id", "tried_at"})
        return shown | {
            "label": watch.fact.label,
            "unit": watch.fact.unit,
            "until": watch.lookup.until and watch.lookup.until.isoformat(),
            "every_seconds": self.every(watch.lookup),
            "sent": [s.url for s in watch.lookup.sent],
        }

    # Checking

    def every(self, lookup: Lookup) -> int:
        """How often the source has something new."""
        if lookup.kind == "weather":
            return self.live.connectors["open_meteo"].fresh_seconds
        source = first_request(lookup, self.live)
        return self.live.connectors[source[0]].fresh_seconds if source else 24 * 3600

    def _due(self, watch: Watch) -> bool:
        if watch.state == "ended":
            return False
        if watch.error and watch.tried_at:
            return self._now() >= watch.tried_at + timedelta(minutes=WATCH_RETRY_MINUTES)
        return self._now() >= watch.checked_at + timedelta(seconds=self.every(watch.lookup))

    def check(self, watch: Watch) -> Watch | None:
        """Asks the source, and flags the plan if the limit is reached."""
        now, today = self._now(), self._today()
        update: dict = {"tried_at": now, "error": None}
        if watch.lookup.until and watch.lookup.until < today:
            update["state"] = "ended"
        else:
            try:
                fact = look_up(
                    watch.lookup,
                    # Where a place is does not change.
                    lambda source, wanted: self.live.fetch(
                        source, wanted, self._closing, fresh=source != "open_meteo_places"
                    ),
                    watch.fact.number,
                    self._language(watch),
                    today,
                    self.planner.country(),
                    self.live.custom,
                )
                value = measure(fact, watch.metric)
                if value is None:
                    raise ModelError("value_missing")
                update |= {"fact": fact, "value": value, "checked_at": now}
            except ModelError as error:
                if error.code == "offline":
                    return None
                update["error"] = error.code
        with self._lock:
            try:
                latest = self._find(watch.project_id, watch.id)
            except ModelError:
                return None  # removed in the meantime
            changed = latest.model_copy(update=update)
            if "value" in update and changed.state != "ended":
                if not changed.reached:
                    changed.state = "watching"
                elif changed.state == "watching":
                    changed.state = "crossed"
            self._save(changed)
        return changed

    @staticmethod
    def _language(watch: Watch) -> str:
        """The words stay in the language that the goal was planned in."""
        return watch.lookup.language or "en"

    def check_now(self, project_id: str, watch_id: str) -> Watch:
        if self.live.mode == "offline":
            raise ModelError("offline")
        watch = self._find(project_id, watch_id)
        return self.check(watch) or watch

    def check_due(self) -> None:
        for watch in self.watches():
            if self._closing.is_set() or self.live.mode == "offline":
                return
            try:
                if self._due(watch):
                    self.check(watch)
            except Cancelled:
                return
            except Exception:
                log.exception("A watched value could not be checked")

    # In the background

    def start(self) -> None:
        def work() -> None:
            while not self._closing.wait(WATCH_LOOK_SECONDS):
                try:
                    self.check_due()
                except Exception:
                    log.exception("The watched values could not be checked")

        self._thread = threading.Thread(target=work, daemon=True, name="watcher")
        self._thread.start()

    def close(self) -> None:
        self._closing.set()
        if self._thread:
            self._thread.join(2)
