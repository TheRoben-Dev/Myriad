"""Queries for understanding, facts, plans and predictions."""

import json
import uuid
from datetime import UTC, datetime
from typing import Literal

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
    """Everything the plan claims about the future, in a form that can be scored later."""

    def row(kind: str, subject: str, source: str, level=None, span: Range | None = None, unit=None):
        return {
            "kind": kind,
            "subject": subject,
            "source": source,
            "level": level,
            "low": span.low if span else None,
            "high": span.high if span else None,
            "unit": unit,
        }

    target, currency = plan.understanding.target, plan.understanding.currency
    rows = [
        row("verdict", target, plan.verdict.source, plan.verdict.code),
        row("total_days", target, plan.total_days.source, span=plan.total_days, unit="days"),
        row("total_cost", target, plan.total_cost.source, span=plan.total_cost, unit=currency),
    ]
    for step in plan.steps:
        rows.append(row("step_days", step.action, step.days.source, span=step.days, unit="days"))
        rows.append(row("step_cost", step.action, step.cost.source, span=step.cost, unit=currency))
    # A risk's likelihood is always the model's judgement in this version.
    rows += [row("risk", risk.description, "estimate", risk.likelihood) for risk in plan.risks]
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
        replaced = {f.conflicts_with for f in gone}
        back += [
            f.model_copy(update={"status": "known"})
            for f in facts
            if f.number in replaced and f.status == "unused"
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
                "INSERT INTO predictions (plan_id, kind, subject, source, level, low, high, unit) "
                "VALUES (:plan_id, :kind, :subject, :source, :level, :low, :high, :unit)",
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
