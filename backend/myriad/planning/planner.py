"""Runs the pipeline for a project in the background, one job at a time."""

import logging
import threading
import traceback
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Literal

from ..config.forecast import DATES_MAX
from ..config.learning import CANDIDATES_MAX
from ..config.live import LINKS_MAX
from ..db.files import StoredFile
from ..db.plans import PlanStore
from ..files.shelf import Shelf
from ..files.tables import query
from ..forecast.chronos import Chronos
from ..forecast.methods import Method, lightgbm
from ..inference.base import Cancelled
from ..inference.runtime import Runtime
from ..live.gateway import Live
from ..models import ModelError
from . import series
from .currencies import rates_needed
from .evidence import Source, same_average
from .learning import Past
from .online import LookingUp, links_in
from .pipeline import Pipeline
from .schemas import Check, Fact, Lookup, Understanding, Verdict
from .sources import Option, about, day_named, options
from .tracking import Finished, TrackStore

log = logging.getLogger("myriad.planning")

STEPS = {
    "understand": ["parse_goal"],
    "questions": ["find_gaps"],
    "plan": [
        "check_numbers", "outline_plans", "generate_plan", "critique_plan", "estimate",
        "judge_feasibility", "explain",
    ],
}  # fmt: skip


def _guess(model: Chronos) -> Method:
    """Chronos finds the length of the pattern itself."""
    return lambda history, steps, season: model.forecast(history, steps)


class Planner:
    def __init__(
        self,
        plans: PlanStore,
        runtime: Runtime,
        shelf: Shelf,
        live: Live,
        *,
        currency: Callable[[], str | None] = lambda: None,
        country: Callable[[], str | None] = lambda: None,
        today: Callable[[], date] = date.today,
        learn: Callable[[], list[str]] = lambda: ["ranges", "rates", "lessons"],
        forecaster: Callable[[], Path | None] = lambda: None,
    ):
        self.plans = plans
        self.runtime = runtime
        self.shelf = shelf
        self.live = live
        self.tracks = TrackStore(plans.db)
        self._steps: list[str] = []
        self._currency = currency
        self.country = country
        self.today = today
        self._learn = learn
        self._forecaster = (
            forecaster  # where the optional forecasting model is, if it is downloaded
        )
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self.project_id: str | None = None
        self.kind: str | None = None
        self.step: str | None = None
        self.part: tuple[int, int] | None = None  # which plan of how many
        self.state = "idle"  # idle, running, stopping, failed
        self.error: ModelError | None = None
        # Impossible as stated. Kept until the user changes something or continues.
        self.blockers: dict[str, tuple[Verdict, list[Check]]] = {}

    def job(self, project_id: str) -> dict | None:
        if self.project_id != project_id or self.state == "idle":
            return None
        return {
            "kind": self.kind,
            "state": self.state,
            "steps": self._steps,
            "step": self.step,
            "part": self.part,
            "loading": self.runtime.state == "loading",
            "error": self.error.as_dict() if self.error else None,
        }

    @property
    def running_project(self) -> str | None:
        return self.project_id if self.state in ("running", "stopping") else None

    def start(
        self,
        project_id: str,
        kind: str,
        language: str,
        *,
        go_on: bool = False,
        look_up: Literal["yes", "again", "no"] = "yes",
    ) -> None:
        """`look_up` is about live data for a plan: `again` chooses new things to look up, and `no`
        only does what the user has approved already."""
        work = {
            "understand": self._understand,
            "questions": self._questions,
            "plan": lambda p, i: self._plan(p, i, go_on, look_up),
        }[kind]
        with self._lock:
            if self.running_project:
                raise ModelError("already_planning")
            self._steps = [*STEPS[kind]]
            understanding = self.plans.understanding(project_id)
            if kind == "plan" and understanding and understanding.options:
                self._steps = [
                    "weigh_options", "generate_plan", "critique_plan", "estimate", "explain",
                ]  # fmt: skip
            if kind == "plan" and self._can_forecast(project_id, understanding):
                self._steps.insert(1, "forecast")  # after the numbers have been checked
            if kind == "plan" and not go_on:
                self._steps = self._online_steps(project_id, look_up) + self._steps
            if kind != "understand" and self._new_files(project_id):
                self._steps.insert(0, "read_files")
            if kind != "understand" and self._must_compare(project_id, understanding):
                self._steps.insert(0, "recall")
            self.project_id, self.kind, self.step = project_id, kind, self._steps[0]
            self.state, self.error, self.part = "running", None, None
            self._cancel = threading.Event()

        def progress(step: str, *part: int) -> None:
            self.step, self.part = step, part or None

        def run() -> None:
            try:
                pipeline = Pipeline(
                    self.runtime,
                    language,
                    self.today(),
                    self._cancel,
                    progress,
                    online=self._can_search(),
                )
                work(pipeline, project_id)
                state, error = "idle", None
            except Cancelled:
                state, error = "idle", None
            except ModelError as problem:
                state, error = "failed", problem
            except Exception as problem:  # noqa: BLE001 - shown to the user, never a silent end
                # Without the message, which can quote what the user wrote.
                where = "".join(traceback.format_tb(problem.__traceback__))
                log.error("Planning failed: %s\n%s", type(problem).__name__, where)
                state, error = "failed", ModelError("planning_failed", type(problem).__name__)
            if self._cancel.is_set():
                state, error = "idle", None
            self.error, self.state = error, state

        self._thread = threading.Thread(target=run, daemon=True, name="planning")
        self._thread.start()

    def cancel(self, project_id: str) -> None:
        with self._lock:
            if self.running_project == project_id:
                self._cancel.set()
                self.state = "stopping"

    def dismiss(self, project_id: str) -> None:
        """Forgets an error once the user has done something else."""
        with self._lock:
            if self.project_id == project_id and self.state == "failed":
                self.state, self.error = "idle", None

    def close(self) -> None:
        self._cancel.set()

    def wait(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)

    # Jobs. Each saves its result only when it is complete, so stopping one changes nothing.

    def _understand(self, pipeline: Pipeline, project_id: str) -> None:
        parsed, understanding, facts = pipeline.understand(self.plans.goal(project_id) or "")
        if parsed.harm != "none":
            self.plans.save_understanding(project_id, understanding)
            self.plans.set_stage(project_id, "support" if parsed.harm == "self" else "declined")
            return
        if not understanding.currency:
            understanding.currency = self._currency()
        self.blockers.pop(project_id, None)
        self.plans.start_over(project_id, understanding, facts)
        for file in self.shelf.store.files(project_id):
            self.shelf.store.set_searched(file.id, None)

    def _questions(self, pipeline: Pipeline, project_id: str) -> None:
        understanding, facts = self._known(pipeline, project_id)
        facts = self._read_files(pipeline, project_id, understanding, facts)
        files = [f for f in self.shelf.store.files(project_id) if f.status == "ready"]
        new = pipeline.questions(
            understanding, facts, [f.name for f in files], self.plans.goal(project_id) or ""
        )
        if new and files:
            # Nothing is asked that a file can answer.
            search = pipeline.search(understanding)
            for file in files:
                wanted = [q for q in new if q.status == "asked" and q.input != "file"]
                if not wanted:
                    break
                source = self._source(project_id, file)
                found, _ = search(source, [*facts, *new], wanted)
                new = list(({f.number: f for f in new} | {f.number: f for f in found}).values())
            # What the file has said already is not confirmed twice.
            new = [
                f
                for f in new
                if not f.evidence
                or not any(same_average(old, f.value, f.unit, f.evidence) for old in facts)
            ]
        self.plans.save_facts(project_id, new)
        self.plans.set_stage(project_id, "interview" if self._waiting(project_id) else "ready")

    def _plan(self, pipeline: Pipeline, project_id: str, go_on: bool, look_up: str) -> None:
        understanding, facts = self._known(pipeline, project_id)
        if self._new_files(project_id):
            self._read_files(pipeline, project_id, understanding, facts)
            if any(f.status == "unsure" for f in self.plans.facts(project_id)):
                # The user decides about these first. The next time, the plan is made.
                self.plans.set_stage(project_id, "interview")
                return
            facts = self.plans.facts(project_id)
        if not go_on:
            if self._look_up(pipeline, project_id, understanding, facts, look_up):
                return  # it is the user's turn
            facts = self.plans.facts(project_id)
        pipeline.not_found = [
            text
            for item in self.plans.lookups(project_id)
            if item.status == "failed" and (text := about(item))
        ]
        # An open question that is skipped counts as not known.
        facts = [f.model_copy(update={"status": "unknown"}) if f.status == "asked" else f
                 for f in facts]  # fmt: skip
        if go_on and project_id in self.blockers:
            checks = self.blockers[project_id][1]
        else:
            checks = pipeline.checks(understanding, facts)
        verdict = pipeline.early_verdict(understanding, checks)
        if verdict and not go_on:
            self.blockers[project_id] = (verdict, checks)
            self.plans.save_facts(project_id, facts, "blocked")
            return
        if self._can_forecast(project_id, understanding):
            left_out = self.plans.left_out(project_id)
            if found := series.find(self._tables(project_id), self.today(), left_out):
                pipeline.forecasts = pipeline.forecast(
                    understanding, facts, found, self._forecasters, left_out
                )
        plan = pipeline.plan(understanding, facts, checks)
        self.plans.save_facts(project_id, facts)
        self.plans.add_plan(project_id, self.runtime.model_id or "", plan)

    # Forecasts

    def _can_forecast(self, project_id: str, understanding: Understanding | None) -> bool:
        """A choice between options is not about where one number is heading."""
        files = self.shelf.store.files(project_id)
        return bool(understanding and not understanding.options) and any(
            f.tables or f.status == "reading" for f in files
        )

    def _tables(self, project_id: str) -> list[tuple[StoredFile, series.Query]]:
        def ask(file: StoredFile) -> series.Query:
            tables = self._database(project_id, file)
            return lambda sql: query(tables, sql, DATES_MAX)[1]

        files = self.shelf.store.files(project_id)
        return [(f, ask(f)) for f in files if f.status == "ready" and f.tables]

    def _forecasters(self) -> dict[str, Method]:
        """What has to beat the simple methods. Loaded for one plan and then let go."""
        found = {"lightgbm": lightgbm}
        try:
            if path := self._forecaster():
                found["chronos"] = _guess(Chronos.load(path))
        except Exception as error:  # noqa: BLE001 - a broken file must not stop the plan
            log.warning("The forecasting model could not be loaded: %s", type(error).__name__)
        return found

    # Online

    def _can_search(self) -> bool:
        return self.live.mode != "offline" and self.live.search_name() is not None

    def _online_steps(self, project_id: str, look_up: str) -> list[str]:
        if self.live.mode == "offline":
            return []
        new = self._chooses(project_id, look_up)
        waiting = any(item.status == "approved" for item in self.plans.lookups(project_id))
        understanding = self.plans.understanding(project_id)
        choose = new and (
            self._can_search() or (understanding and self._offered(project_id, understanding, "en"))
        )
        steps = ["choose_searches"] if choose else []
        if not new and understanding:
            new = bool(self._simple(project_id, understanding, self.plans.facts(project_id), True))
        # In automatic mode, or with something approved, it goes on to look things up at once.
        return steps + (["look_up"] if waiting or (new and self.live.mode == "automatic") else [])

    def _chooses(self, project_id: str, look_up: str) -> bool:
        return look_up == "again" or (look_up == "yes" and not self.plans.looked_up(project_id))

    def _look_up(
        self,
        pipeline: Pipeline,
        project_id: str,
        understanding: Understanding,
        facts: list[Fact],
        look_up: str,
    ) -> bool:
        """Chooses what to look up, asks the user first if that is what they want, and does it. True
        if the plan has to wait for the user."""
        if self.live.mode == "offline":
            return False
        if self._chooses(project_id, look_up):
            new = self._choose(pipeline, project_id, understanding, facts)
            self.plans.save_lookups(project_id, new)
            self.plans.set_looked_up(project_id)
        elif new := self._simple(project_id, understanding, facts, True):
            # Also when the user wants no searches: amounts in two currencies need a rate, and the
            # user has pointed at the link. Each one is only offered once.
            self.plans.save_lookups(project_id, self._numbered(project_id, new))
            self.plans.set_looked_up(project_id)
        lookups = [
            item
            for item in self.plans.lookups(project_id)
            if item.status == "approved"
            or (item.status == "proposed" and (look_up != "no" or item.kind in ("rate", "page")))
        ]
        if self.live.mode == "ask" and any(item.status == "proposed" for item in lookups):
            self.plans.set_stage(project_id, "lookups")
            return True
        approved = lookups
        if not approved:
            return False
        self.step = "look_up"

        def save(lookup: Lookup, found: list[Fact]) -> list[Fact]:
            self.plans.save_facts(project_id, found)
            self.plans.save_lookups(project_id, [lookup])
            return self.plans.facts(project_id)

        looking = LookingUp(
            self.live,
            pipeline,
            understanding,
            pipeline.language,
            self._cancel,
            save,
            self.country(),
        )
        facts = looking(approved, facts)
        if any(f.status == "unsure" for f in facts):
            self.plans.set_stage(project_id, "interview")
            return True
        if self._simple(project_id, understanding, facts, True):
            # A page had a price in another currency.
            return self._look_up(pipeline, project_id, understanding, facts, "no")
        return False

    def _choose(
        self,
        pipeline: Pipeline,
        project_id: str,
        understanding: Understanding,
        facts: list[Fact],
    ) -> list[Lookup]:
        """Code finds the rates and the links. The model chooses the searches, and which of the other
        sources would help."""
        found = self._simple(project_id, understanding, facts, False)
        offered = self._offered(project_id, understanding, pipeline.language)
        found += pipeline.sources(understanding, facts, offered)
        if self._can_search():
            names = [f.name for f in self.shelf.store.files(project_id)]
            earlier = [item.query for item in self.plans.lookups(project_id) if item.query]
            found += [
                {"kind": "search", "query": s.query, "reason": s.reason}
                for s in pipeline.searches(understanding, facts, earlier, names)
            ]
        return self._numbered(project_id, found)

    def _offered(
        self, project_id: str, understanding: Understanding, language: str
    ) -> list[Option]:
        """Weather, statistics and the user's own sources that could matter and are not known yet."""
        today = self.today()
        current = {
            f.evidence.online.key
            for f in self.plans.facts(project_id)
            if f.evidence and f.evidence.online and f.evidence.online.old_after > today
        }
        waiting = [
            i for i in self.plans.lookups(project_id) if i.status in ("proposed", "approved")
        ]
        known = {*current, *(i.key for i in waiting)} - {None}
        found = options(
            understanding,
            today,
            language,
            self.country(),
            self.live.custom,
            known,
            self.plans.goal(project_id) or "",
        )
        # Which place it is about is only known when the model has chosen. A new date is a new question.
        if any(
            i.kind == "weather"
            and i.key in known
            and i.until
            and (i.until == understanding.deadline or day_named(understanding, i.until))
            for i in self.plans.lookups(project_id)
        ):
            found = [o for o in found if o.lookup["kind"] != "weather"]
        return found

    def _numbered(self, project_id: str, found: list[dict]) -> list[Lookup]:
        start = max((item.number for item in self.plans.lookups(project_id)), default=0) + 1
        return [Lookup(number=n, status="proposed", **item) for n, item in enumerate(found, start)]

    def _simple(
        self, project_id: str, understanding: Understanding, facts: list[Fact], once: bool
    ) -> list[dict]:
        """The rates and links that code finds. `once` leaves out all that has been offered before."""
        before = self.plans.lookups(project_id)
        # A new round may try again what failed, and offer what the user said no to.
        old = [i for i in before if once or i.status in ("done", "approved", "proposed")]
        texts = [self.plans.goal(project_id) or ""]
        texts += [f.value for f in facts if f.source == "answer" and isinstance(f.value, str)]
        known = {item.url for item in old}
        # A rate is only left out while it waits. One that has become old is fetched again.
        known |= {(i.base, i.quote) for i in old if once or i.status != "done"}
        found = [
            {"kind": "rate", "base": base, "quote": quote}
            for base, quote in rates_needed(understanding, facts, self.today())
            if (base, quote) not in known
        ]
        found += [
            {"kind": "page", "url": url} for url in links_in(texts)[:LINKS_MAX] if url not in known
        ]
        return found

    # Files

    def _new_files(self, project_id: str) -> bool:
        return any(
            f.status == "reading" or (f.status == "ready" and f.searched is None)
            for f in self.shelf.store.files(project_id)
        )

    def _waiting(self, project_id: str) -> bool:
        return any(f.status in ("asked", "unsure") for f in self.plans.facts(project_id))

    def _database(self, project_id: str, file: StoredFile) -> dict[str, tuple[Path, str]]:
        database = self.shelf.folder_of(project_id, file.id) / "tables.duckdb"
        return {t["name"]: (database, t["name"]) for t in file.tables}

    def _source(self, project_id: str, file) -> Source:
        tables = self._database(project_id, file)
        return Source(
            file,
            self.shelf.store.passages(file.id),
            lambda sql, **limits: query(tables, sql, **limits),
        )

    def _read_files(
        self, pipeline: Pipeline, project_id: str, understanding: Understanding, facts: list[Fact]
    ) -> list[Fact]:
        """Searches the files that are new. What each of them gave is saved at once."""
        if not self._new_files(project_id):
            return facts
        search = pipeline.search(understanding)
        while any(f.status == "reading" for f in self.shelf.store.files(project_id)):
            if self._cancel.wait(0.2):
                raise Cancelled
        for file in self.shelf.store.files(project_id):
            if file.status != "ready" or file.searched is not None:
                continue
            found, read = search(self._source(project_id, file), facts)
            self.plans.save_facts(project_id, found)
            self.shelf.store.set_searched(file.id, read)
            facts = self.plans.facts(project_id)
        return facts

    def _known(self, pipeline: Pipeline, project_id: str):
        understanding = self.plans.understanding(project_id)
        if not understanding:
            raise ModelError("not_understood")
        if self.plans.outdated(project_id):
            pipeline.past = Past()
            understanding = pipeline.reread(self.plans.goal(project_id) or "", understanding)
            self.plans.save_understanding(project_id, understanding)
            self.blockers.pop(project_id, None)
        pipeline.past = self._recall(pipeline, project_id, understanding)
        return understanding, self.plans.facts(project_id)

    # Earlier goals

    def _earlier(self, project_id: str) -> list[Finished]:
        return [f for f in self.tracks.finished() if f.track.project_id != project_id]

    def _compared_with(self, understanding: Understanding, goals: list[Finished]) -> dict:
        """What a choice of similar goals rests on. The same again needs no new choice."""
        return {
            "asked": 2,  # goes up when the question changes, so that older choices are made again
            "goal": understanding.target,
            "earlier": [[g.track.project_id, g.plan.understanding.target] for g in goals],
        }

    def _candidates(self, project_id: str) -> list[Finished]:
        """The newest, and only when something depends on which ones are alike."""
        if not {"rates", "lessons"} & {*self._learn()}:
            return []
        return [f for f in self._earlier(project_id) if f.outcome.counts][-CANDIDATES_MAX:]

    def _must_compare(self, project_id: str, understanding: Understanding | None) -> bool:
        goals = self._candidates(project_id)
        if not goals or not understanding:
            return False
        saved = self.plans.similar(project_id) or {}
        return saved.get("from") != self._compared_with(understanding, goals)

    def _recall(self, pipeline: Pipeline, project_id: str, understanding: Understanding) -> Past:
        goals = self._candidates(project_id)
        if self._must_compare(project_id, understanding):
            found = pipeline.similar(understanding, [g.plan.understanding for g in goals])
            alike = {
                "from": self._compared_with(understanding, goals),
                "goals": [goals[n].track.project_id for n in found],
            }
            self.plans.save_similar(project_id, alike)
        chosen = {*(self.plans.similar(project_id) or {}).get("goals", [])}
        return Past(
            finished=self._earlier(project_id),
            similar=[g for g in goals if g.track.project_id in chosen],
            use=frozenset(self._learn()),
        )
