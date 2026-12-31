"""Local HTTP API. Every request needs the token created for this launch."""

import secrets
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from ..db import Database
from ..db.store import NewProject, Project, Settings, Store
from ..files.shelf import Shelf
from ..hardware import Hardware, detect
from ..inference.runtime import Runtime
from ..live.net import origin
from ..models import ModelError
from ..models.library import Library
from ..planning.planner import Planner
from ..planning.watching import Watcher
from .export import export_routes
from .live import live_routes
from .models import model_routes
from .plans import plan_routes
from .tracks import track_routes
from .watches import watch_routes

APP_ORIGIN = "tauri://localhost"
DEV_ORIGIN = "http://localhost:1420"


class Health(BaseModel):
    status: str
    database_version: int
    data_dir: str
    leftovers_stopped: int


def create_app(
    db: Database,
    token: str,
    host: str,
    library: Library,
    runtime: Runtime,
    planner: Planner,
    shelf: Shelf,
    watcher: Watcher,
    *,
    dev: bool = False,
    leftovers_stopped: int = 0,
) -> FastAPI:
    app = FastAPI(title="Myriad", docs_url=None, redoc_url=None, openapi_url=None)
    store = Store(db)
    expected = f"Bearer {token}".encode()

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # The Host check stops a website from reaching us through DNS rebinding.
        if request.headers.get("host") != host:
            return JSONResponse({"detail": "Wrong host"}, status_code=403)
        given = request.headers.get("authorization", "").encode("utf-8", "replace")
        if not secrets.compare_digest(given, expected):
            return JSONResponse({"detail": "Missing or wrong token"}, status_code=401)
        return await call_next(request)

    # Added last, so it runs first and answers preflight requests.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[APP_ORIGIN, DEV_ORIGIN] if dev else [APP_ORIGIN],
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.exception_handler(ModelError)
    async def model_error(_: Request, error: ModelError) -> JSONResponse:
        return JSONResponse({"error": error.as_dict()}, status_code=409)

    app.include_router(model_routes(library, runtime))
    app.include_router(plan_routes(planner.plans, planner, shelf, watcher))
    app.include_router(watch_routes(watcher))
    app.include_router(track_routes(planner))
    app.include_router(export_routes())
    app.include_router(live_routes(planner.live, store))

    @app.get("/health")
    def health() -> Health:
        return Health(
            status="ok",
            database_version=db.version(),
            data_dir=str(Path(db.path).parent),
            leftovers_stopped=leftovers_stopped,
        )

    @app.get("/hardware")
    def hardware() -> Hardware:
        return detect(Path(db.path).parent)

    @app.get("/settings")
    def get_settings() -> Settings:
        return store.settings()

    @app.put("/settings")
    def put_settings(settings: Settings) -> Settings:
        if settings.searxng_url:
            origin(settings.searxng_url)
        return store.save_settings(settings)

    @app.get("/projects")
    def list_projects() -> list[Project]:
        tracks = planner.tracks.summaries(planner.today())
        return [p.model_copy(update={"track": tracks.get(p.id)}) for p in store.projects()]

    @app.post("/projects", status_code=201)
    def create_project(new: NewProject) -> Project:
        return store.create_project(new)

    @app.delete("/projects/{project_id}", status_code=204)
    def delete_project(project_id: str) -> None:
        planner.cancel(project_id)
        if not store.delete_project(project_id):
            raise HTTPException(404, "No such project")
        shelf.forget(project_id)

    return app
