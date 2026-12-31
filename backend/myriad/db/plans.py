"""Queries for understanding, facts, plans and predictions."""

import json
import uuid
from datetime import UTC, datetime
from typing import Literal

from ..config.forecast import RANGE_SHARE
from ..planning.schemas import READER, Fact, Lookup, Plan, Range, SavedPlan, Understanding
from . import Database

# new: only the goal text. understood: waiting for the user to confirm. interview: questions are
# open or all answered. lookups: waits for the user to approve what is sent. blocked: impossible as stated, before any plan. planned: has a plan.
Stage = Literal[
    "new",
    "understood",
    "interview",
    "ready",
    "lookups",
    "blocked",
    "planned",
    "declined",
    "support",
]


def predictions(plan: Plan) -> list[dict]:
    """Everything the plan claims about the future, in a form that can be scored later. `way` tells the
    plans apart. The recommended one is 0, and the user may follow another."""
    target, currency = plan.understanding.target, plan.understanding.currency
    rows = []

    def add(kind: str, subject: str, source: str, *, way=0, level=None, span=None, unit=None):
        rows.append(
            {
                "way": way,
                "kind": kind,
                "subject": subject,
                "source": source,
                "level": level,
                "low": span.low if span else None,
                "typical": getattr(span, "typical", getattr(span, "middle", None)),
                "high": span.high if span else None,
                "coverage": getattr(span, "coverage", None),
                "unit": unit,
            }
        )

    add("verdict", target, plan.verdict.source, level=plan.verdict.code)
    for rate in plan.rates:
        # As the source says it, for the goal itself.
        low, high = (1 - rate.high, 1 - rate.low) if rate.opposite else (rate.low, rate.high)
        share = Range(low=low, high=high, typical=(low + high) / 2, source="base_rate")
        add("goal_rate", rate.what, "base_rate", span=share, unit="share")
    if plan.own_rate and plan.own_rate.enough:
        own = plan.own_rate
        share = Range(low=own.low, high=own.high, typical=own.reached / own.total, source="data")
        add("goal_rate", target, "data", span=share, unit="share")
    for forecast in plan.forecasts:
        if forecast.ahead:
            end = forecast.ahead[-1]
            span = Range(
                low=end.low, high=end.high, typical=end.middle, source="data", coverage=RANGE_SHARE
            )
            subject = f"{forecast.label}, {forecast.until}"
            add("forecast", subject, "data", span=span, unit=forecast.unit)
            if forecast.chance:
                add("forecast_chance", subject, "data", span=forecast.chance, unit="share")
    for way, one in enumerate((plan, *plan.others)):
        days, cost = one.total_days, one.total_cost
        add("total_days", target, days.source, way=way, span=days, unit="days")
        add("total_cost", target, cost.source, way=way, span=cost, unit=currency)
        if one.chance:
            add("chance", one.title, one.chance.source, way=way, span=one.chance, unit="share")
        for step in one.steps:
            add("step_days", step.action, step.days.source, way=way, span=step.days, unit="days")
            add("step_cost", step.action, step.cost.source, way=way, span=step.cost, unit=currency)
        for risk in one.risks:
            chance = risk.effect.chance if risk.effect else None
            add(
                "risk",
                risk.description,
                chance.source if chance else "estimate",
                way=way,
                level=risk.likelihood,
                span=chance,
                unit="share",
            )
    return rows


class PlanStore:
    def __init__(self, db: Database):
        self.db = db

    def goal(self, project_id: str) -> str | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT goal FROM projects WHERE id = ?", (project_id,)).fetchone()
        return row["goal"] if row else None

    def stage(self, project_id: str) -> Stage | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT stage FROM projects WHERE id = ?", (project_id,)).fetchone()
        return row["stage"] if row else None

    def set_stage(self, project_id: str, stage: Stage) -> None:
        with self.db.connect() as conn:
            self._set_stage(conn, project_id, stage)

    @staticmethod
    def _set_stage(conn, project_id: str, stage: Stage) -> None:
        conn.execute(
            "UPDATE projects SET stage = ?, updated_at = ? WHERE id = ?",
            (stage, datetime.now(UTC).isoformat(), project_id),
        )

    def understanding(self, project_id: str) -> Understanding | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT understanding FROM projects WHERE id = ?", (project_id,)
            ).fetchone()
        return Understanding.model_validate_json(row[0]) if row and row[0] else None

    def outdated(self, project_id: str) -> bool:
        """Read by an older version that took a choice for a target, or two options for one."""
        understanding = self.understanding(project_id)
        if not understanding or understanding.reader >= READER:
            return False
        return understanding.reader == 1 or bool(understanding.options)

    def save_understanding(self, project_id: str, understanding: Understanding) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE projects SET understanding = ? WHERE id = ?",
                (understanding.model_dump_json(), project_id),
            )

    def facts(self, project_id: str) -> list[Fact]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM facts WHERE project_id = ? ORDER BY number", (project_id,)
            ).fetchall()
        return [
            Fact(
                number=r["number"],
                source=r["source"],
                status=r["status"],
                **json.loads(r["content"]),
            )
            for r in rows
        ]

    def save_facts(self, project_id: str, facts: list[Fact], stage: Stage | None = None) -> None:
        """Adds or updates facts, together with the new stage if there is one."""
        now = datetime.now(UTC).isoformat()
        with self.db.connect() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO facts "
                "(project_id, number, source, status, content, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (
                        project_id,
                        f.number,
                        f.source,
                        f.status,
                        f.model_dump_json(exclude={"number", "source", "status"}),
                        now,
                    )
                    for f in facts
                ],
            )
            if stage:
                self._set_stage(conn, project_id, stage)

    def drop_file(self, project_id: str, file_id: str) -> None:
        """Takes back what a removed file has said. Plans that are made keep their own copy."""
        facts = self.facts(project_id)
        gone = [f for f in facts if f.evidence and f.evidence.file_id == file_id]
        # A question that the file had answered is open again.
        back = [
            f.model_copy(
                update={"source": "answer", "status": "asked", "value": None, "evidence": None}
            )
            for f in gone
            if f.why
        ]
        replaced, numbers = {f.conflicts_with for f in gone}, {f.number for f in gone}
        back += [
            f.model_copy(update={"status": "known", "conflicts_with": None, "left_out": None})
            for f in facts
            if f.number not in numbers
            and f.status == "unused"
            and (f.number in replaced or f.conflicts_with in numbers)
        ]
        with self.db.connect() as conn:
            conn.executemany(
                "DELETE FROM facts WHERE project_id = ? AND number = ?",
                [(project_id, f.number) for f in gone],
            )
        self.save_facts(project_id, back)

    def lookups(self, project_id: str) -> list[Lookup]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM lookups WHERE project_id = ? ORDER BY number", (project_id,)
            ).fetchall()
        return [
            Lookup(number=r["number"], status=r["status"], **json.loads(r["content"])) for r in rows
        ]

    def save_lookups(self, project_id: str, lookups: list[Lookup]) -> None:
        with self.db.connect() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO lookups (project_id, number, status, content) "
                "VALUES (?, ?, ?, ?)",
                [
                    (
                        project_id,
                        item.number,
                        item.status,
                        item.model_dump_json(exclude={"number", "status"}),
                    )
                    for item in lookups
                ],
            )

    def drop_lookup(self, project_id: str, number: int) -> bool:
        """Only one that has not been used. The others show what has been sent."""
        with self.db.connect() as conn:
            return bool(
                conn.execute(
                    "DELETE FROM lookups WHERE project_id = ? AND number = ? "
                    "AND status IN ('proposed', 'approved')",
                    (project_id, number),
                ).rowcount
            )

    def similar(self, project_id: str) -> dict | None:
        """Which earlier goals are like this one, and what that was decided from."""
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT similar FROM projects WHERE id = ?", (project_id,)
            ).fetchone()
        return json.loads(row[0]) if row and row[0] else None

    def save_similar(self, project_id: str, found: dict) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE projects SET similar = ? WHERE id = ?", (json.dumps(found), project_id)
            )

    def left_out(self, project_id: str) -> list[str]:
        """What the user does not want to see forecast for this goal."""
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT not_forecast FROM projects WHERE id = ?", (project_id,)
            ).fetchone()
        return json.loads(row[0]) if row and row[0] else []

    def leave_out(self, project_id: str, key: str, out: bool) -> None:
        keys = [k for k in self.left_out(project_id) if k != key] + ([key] if out else [])
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE projects SET not_forecast = ? WHERE id = ?", (json.dumps(keys), project_id)
            )

    def looked_up(self, project_id: str) -> bool:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT looked_up FROM projects WHERE id = ?", (project_id,)
            ).fetchone()
        return bool(row and row[0])

    def set_looked_up(self, project_id: str) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE projects SET looked_up = ? WHERE id = ?",
                (datetime.now(UTC).isoformat(), project_id),
            )

    def start_over(self, project_id: str, understanding: Understanding, facts: list[Fact]) -> None:
        """Stores a new reading of the goal. Answers to earlier questions no longer apply."""
        self.save_understanding(project_id, understanding)
        with self.db.connect() as conn:
            conn.execute("DELETE FROM facts WHERE project_id = ?", (project_id,))
            conn.execute("DELETE FROM lookups WHERE project_id = ?", (project_id,))
            conn.execute("DELETE FROM watches WHERE project_id = ?", (project_id,))
            conn.execute("UPDATE projects SET looked_up = NULL WHERE id = ?", (project_id,))
        self.save_facts(project_id, facts, "understood")

    def add_plan(self, project_id: str, model_id: str, plan: Plan) -> SavedPlan:
        plan_id, now = uuid.uuid4().hex, datetime.now(UTC).isoformat()
        with self.db.connect() as conn:
            version = conn.execute(
                "SELECT COALESCE(MAX(version), 0) + 1 FROM plans WHERE project_id = ?",
                (project_id,),
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO plans (id, project_id, version, model_id, verdict, content, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    plan_id,
                    project_id,
                    version,
                    model_id,
                    plan.verdict.code,
                    plan.model_dump_json(),
                    now,
                ),
            )
            conn.executemany(
                "INSERT INTO predictions (plan_id, way, kind, subject, source, level, low, typical, "
                "high, coverage, unit) VALUES (:plan_id, :way, :kind, :subject, :source, :level, "
                ":low, :typical, :high, :coverage, :unit)",
                [p | {"plan_id": plan_id} for p in predictions(plan)],
            )
            self._set_stage(conn, project_id, "planned")
        return SavedPlan(version=version, model_id=model_id, created_at=now, plan=plan)

    def versions(self, project_id: str) -> list[dict]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT version, verdict, created_at FROM plans WHERE project_id = ? "
                "ORDER BY version DESC",
                (project_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def plan(self, project_id: str, version: int) -> SavedPlan | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM plans WHERE project_id = ? AND version = ?", (project_id, version)
            ).fetchone()
        return row and SavedPlan(
            version=row["version"],
            model_id=row["model_id"],
            created_at=row["created_at"],
            plan=Plan.model_validate_json(row["content"]),
        )
