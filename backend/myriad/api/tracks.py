"""Routes for following a plan, saying how it went, and what Myriad has learned from that."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..models import ModelError
from ..planning.learning import calibration
from ..planning.planner import Planner
from ..planning.tracking import Outcome, review


class Follow(BaseModel):
    version: int
    way: int = Field(default=0, ge=0, le=5)


class StepMark(BaseModel):
    # The day it was finished. None if it is not done after all.
    on: date | None


class Ending(BaseModel):
    started: date
    outcome: Outcome | None


def track_routes(planner: Planner) -> APIRouter:
    routes = APIRouter()
    tracks = planner.tracks

    def must_exist(project_id: str) -> None:
        if planner.plans.goal(project_id) is None:
            raise HTTPException(404, "No such project")

    @routes.put("/projects/{project_id}/track", status_code=204)
    def follow(project_id: str, plan: Follow) -> None:
        must_exist(project_id)
        tracks.follow(project_id, plan.version, plan.way, planner.today())

    @routes.delete("/projects/{project_id}/track", status_code=204)
    def stop(project_id: str) -> None:
        tracks.stop(project_id)

    @routes.put("/projects/{project_id}/track/steps/{step}", status_code=204)
    def mark(project_id: str, step: Annotated[int, Field(ge=1)], mark: StepMark) -> None:
        if mark.on and mark.on > planner.today():
            raise ModelError("wrong_dates")
        tracks.mark(project_id, step, mark.on)

    @routes.put("/projects/{project_id}/track/outcome", status_code=204)
    def finish(project_id: str, ending: Ending) -> None:
        tracks.finish(project_id, ending.started, ending.outcome, planner.today())

    @routes.get("/history")
    def history() -> dict:
        """All finished goals, the newest first, and how good the predictions have been."""
        goals = tracks.finished()
        return {
            "calibration": calibration(goals),
            "goals": [
                {
                    "id": g.track.project_id,
                    "goal": g.plan.understanding.target,
                    "currency": g.plan.understanding.currency,
                    "choosing": bool(g.plan.understanding.options),
                    "outcome": g.outcome,
                    "review": review(g),
                }
                for g in reversed(goals)
            ],
        }

    return routes
