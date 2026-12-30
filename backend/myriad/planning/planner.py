"""Runs the pipeline for a project in the background, one job at a time."""

import logging
import threading
import traceback
from collections.abc import Callable
from datetime import date

from ..db.plans import PlanStore
from ..inference.base import Cancelled
from ..inference.runtime import Runtime
from ..models import ModelError
from .pipeline import Pipeline
from .schemas import Check, Verdict

log = logging.getLogger("myriad.planning")

STEPS = {
    "understand": ["parse_goal"],
    "questions": ["find_gaps"],
    "plan": [
        "check_numbers", "generate_plan", "critique_plan", "judge_feasibility", "explain",
    ],
}  # fmt: skip


class Planner:
    def __init__(
        self,
        plans: PlanStore,
        runtime: Runtime,
        *,
        currency: Callable[[], str | None] = lambda: None,
        today: Callable[[], date] = date.today,
    ):
        self.plans = plans
        self.runtime = runtime
        self._currency = currency
        self._today = today
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self.project_id: str | None = None
        self.kind: str | None = None
        self.step: str | None = None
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
            "steps": STEPS[self.kind],
            "step": self.step,
            "loading": self.runtime.state == "loading",
            "error": self.error.as_dict() if self.error else None,
        }

    @property
    def running_project(self) -> str | None:
        return self.project_id if self.state in ("running", "stopping") else None

    def start(self, project_id: str, kind: str, language: str, *, go_on: bool = False) -> None:
        work = {
            "understand": self._understand,
            "questions": self._questions,
            "plan": lambda p, i: self._plan(p, i, go_on),
        }[kind]
        with self._lock:
            if self.running_project:
                raise ModelError("already_planning")
            self.project_id, self.kind, self.step = project_id, kind, STEPS[kind][0]
            self.state, self.error = "running", None
            self._cancel = threading.Event()

        def progress(step: str) -> None:
            self.step = step

        def run() -> None:
            try:
                pipeline = Pipeline(self.runtime, language, self._today(), self._cancel, progress)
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

    def _questions(self, pipeline: Pipeline, project_id: str) -> None:
        understanding, facts = self._known(project_id)
        new = pipeline.questions(understanding, facts)
        self.plans.save_facts(project_id, new, "interview" if new else "ready")

    def _plan(self, pipeline: Pipeline, project_id: str, go_on: bool) -> None:
        understanding, facts = self._known(project_id)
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
        plan = pipeline.plan(understanding, facts, checks)
        self.plans.save_facts(project_id, facts)
        self.plans.add_plan(project_id, self.runtime.model_id or "", plan)

    def _known(self, project_id: str):
        understanding = self.plans.understanding(project_id)
        if not understanding:
            raise ModelError("not_understood")
        return understanding, self.plans.facts(project_id)
