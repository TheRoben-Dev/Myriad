"""Routes for watched values."""

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..planning.watching import NewWatch, Watcher


class Use(BaseModel):
    language: Literal["en", "sv"]


def watch_routes(watcher: Watcher) -> APIRouter:
    routes = APIRouter(prefix="/projects/{project_id}/watches")

    def must_exist(project_id: str) -> None:
        if watcher.plans.goal(project_id) is None:
            raise HTTPException(404, "No such project")

    @routes.post("", status_code=201)
    def add(project_id: str, new: NewWatch) -> dict:
        must_exist(project_id)
        return {"id": watcher.add(project_id, new).id}

    @routes.delete("/{watch_id}", status_code=204)
    def remove(project_id: str, watch_id: str) -> None:
        watcher.remove(project_id, watch_id)

    @routes.post("/{watch_id}/use", status_code=202)
    def use(project_id: str, watch_id: str, choice: Use) -> None:
        watcher.use(project_id, watch_id, choice.language)

    @routes.post("/{watch_id}/keep", status_code=204)
    def keep(project_id: str, watch_id: str) -> None:
        watcher.keep(project_id, watch_id)

    @routes.post("/{watch_id}/check")
    def check(project_id: str, watch_id: str) -> dict:
        return watcher.view(watcher.check_now(project_id, watch_id))

    return routes
