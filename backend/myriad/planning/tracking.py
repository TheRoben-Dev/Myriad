"""Following a plan, and what came of it. This is what Myriad later learns from."""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from ..db import Database
from ..models import ModelError
from .schemas import Plan, Range, Variant

Surprise = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=300)]
# dropped: the user no longer wanted it, which says nothing about how it would have gone.
Result = Literal["reached", "partly", "missed", "dropped"]


class Outcome(BaseModel):
    result: Result
    ended: date
    cost: float | None = Field(default=None, ge=0, lt=1e15, allow_inf_nan=False)
    happened: list[int] = Field(default=[], max_length=20)  # the risks that came true, from 1
    surprises: list[Surprise] = Field(default=[], max_length=5)
    counts: bool = True  # whether Myriad may learn from it


class Track(BaseModel):
    project_id: str
    version: int
    way: int  # 0 is the recommended plan, then the others
    started: date
    done: dict[int, date] = {}  # when each step was finished, by its number
    outcome: Outcome | None = None


class Measured(BaseModel):
    """What was predicted beside what happened."""

    predicted: Range
    actual: float
    inside: bool


class Finished(BaseModel):
    """A followed plan with its outcome."""

    track: Track
    plan: Plan

    @property
    def way(self) -> Variant:
        return way_of(self.plan, self.track.way)

    @property
    def outcome(self) -> Outcome:
        return self.track.outcome

    @property
    def days(self) -> int:
        return (self.outcome.ended - self.track.started).days


def way_of(plan: Plan, way: int) -> Variant:
    return plan if way == 0 else plan.others[way - 1]


def review(done: Finished) -> dict:
    """How the plan compares with what happened. The time only counts when the goal was finished."""
    way, outcome = done.way, done.outcome
    shown: dict = {"days": None, "cost": None}
    if outcome.result in ("reached", "partly"):
        span, actual = way.total_days, float(done.days)
        # The same day is as exact as dates are.
        inside = span.low - 1 < actual < span.high + 1
        shown["days"] = Measured(predicted=span, actual=actual, inside=inside)
    if outcome.cost is not None and outcome.result != "dropped":
        span = way.total_cost
        # A price that was known to the krona still differs by some.
        near = 0.02 * span.high
        inside = span.low - near <= outcome.cost <= span.high + near
        shown["cost"] = Measured(predicted=span, actual=outcome.cost, inside=inside)
    shown["on_time"] = (
        None
        if not done.plan.understanding.deadline or outcome.result != "reached"
        else outcome.ended <= done.plan.understanding.deadline
    )
    return shown


class TrackStore:
    def __init__(self, db: Database):
        self.db = db

    def _rows(self, where: str = "", *values) -> list[tuple[Track, Plan]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT tracks.content AS track, plans.content AS plan FROM tracks "
                f"JOIN plans ON plans.id = tracks.plan_id {where} ORDER BY tracks.rowid",
                values,
            ).fetchall()
        return [
            (Track.model_validate_json(r["track"]), Plan.model_validate_json(r["plan"]))
            for r in rows
        ]

    def track(self, project_id: str) -> tuple[Track, Plan] | None:
        return next(iter(self._rows("WHERE tracks.project_id = ?", project_id)), None)

    def finished(self) -> list[Finished]:
        """The one that ended first comes first."""
        found = [
            Finished(track=track, plan=plan)
            for track, plan in self._rows("WHERE tracks.state = 'finished'")
        ]
        return sorted(found, key=lambda f: f.outcome.ended)

    def _must_find(self, project_id: str) -> tuple[Track, Plan]:
        if not (found := self.track(project_id)):
            raise ModelError("not_followed")
        return found

    def _save(self, track: Track) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE tracks SET state = ?, content = ? WHERE project_id = ?",
                (
                    "finished" if track.outcome else "following",
                    track.model_dump_json(),
                    track.project_id,
                ),
            )

    def follow(self, project_id: str, version: int, way: int, today: date) -> None:
        """Starts now. Another plan for the same goal takes the place of the one before it."""
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT id, content FROM plans WHERE project_id = ? AND version = ?",
                (project_id, version),
            ).fetchone()
            if not row or not 0 <= way <= len(Plan.model_validate_json(row["content"]).others):
                raise ModelError("no_such_plan")
            track = Track(project_id=project_id, version=version, way=way, started=today)
            conn.execute(
                "INSERT OR REPLACE INTO tracks (project_id, plan_id, state, content) "
                "VALUES (?, ?, 'following', ?)",
                (project_id, row["id"], track.model_dump_json()),
            )

    def stop(self, project_id: str) -> None:
        with self.db.connect() as conn:
            conn.execute("DELETE FROM tracks WHERE project_id = ?", (project_id,))

    def mark(self, project_id: str, step: int, on: date | None) -> None:
        """A step is done on a day, or not done after all."""
        track, plan = self._must_find(project_id)
        if not 1 <= step <= len(way_of(plan, track.way).steps):
            raise ModelError("no_such_plan")
        track.done.pop(step, None)
        if on:
            track.done[step] = on
        self._save(track)

    def finish(
        self, project_id: str, started: date, outcome: Outcome | None, today: date | None = None
    ) -> None:
        """What came of it. None opens it again."""
        track, plan = self._must_find(project_id)
        if outcome:
            if not started <= outcome.ended <= (today or outcome.ended):
                raise ModelError("wrong_dates")
            risks = len(way_of(plan, track.way).risks)
            outcome.happened = sorted({n for n in outcome.happened if 1 <= n <= risks})
        track.started, track.outcome = started, outcome
        self._save(track)

    def view(self, project_id: str, today: date) -> dict | None:
        found = self.track(project_id)
        if not found:
            return None
        track, plan = found
        way = way_of(plan, track.way)
        return track.model_dump(mode="json") | {
            "title": way.title,
            "steps": len(way.steps),
            "due": is_due(track, plan, today),
            "review": review(Finished(track=track, plan=plan)) if track.outcome else None,
        }

    def summaries(self, today: date) -> dict[str, dict]:
        """For the list of goals."""
        return {
            track.project_id: {
                "done": len(track.done),
                "steps": len(way_of(plan, track.way).steps),
                "due": is_due(track, plan, today),
                "result": track.outcome.result if track.outcome else None,
            }
            for track, plan in self._rows()
        }


def is_due(track: Track, plan: Plan, today: date) -> bool:
    """Whether it is time to ask how it went: all steps are done, or the deadline has passed."""
    if track.outcome:
        return False
    deadline = plan.understanding.deadline
    all_done = len(track.done) >= len(way_of(plan, track.way).steps)
    # A deadline that had passed when the user began says nothing.
    return all_done or bool(deadline and track.started <= deadline < today)
