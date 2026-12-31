"""Routes for the Models screen."""

from pathlib import Path
from typing import Literal

import psutil
from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..inference.runtime import Runtime
from ..models import ModelError
from ..models.catalog import recommend
from ..models.library import Library

TEST_PROMPTS = {
    "en": "In one or two sentences, why does a good plan name its biggest risk?",
    "sv": "Varför tar en bra plan upp sin största risk? Svara med en eller två meningar.",
}


class LoadChoice(BaseModel):
    context: int | None = Field(default=None, ge=1024, le=1_048_576)
    gpu_layers: int | None = Field(default=None, ge=0, le=1000)


class Test(BaseModel):
    language: Literal["en", "sv"] = "en"


class ImportFile(BaseModel):
    path: str


class Folder(BaseModel):
    path: str | None


def _folder_free(folder: Path) -> int | None:
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    try:
        return psutil.disk_usage(str(folder)).free
    except OSError:
        return None


def overview(library: Library, runtime: Runtime) -> dict:
    installed = {m.id: m for m in library.store.models()}
    memory_total = psutil.virtual_memory().total
    best = recommend(library.catalog, memory_total)
    active = runtime.status()
    rows = []
    for known in library.catalog.models:
        rows.append(
            known.model_dump(exclude={"filename", "revision", "sha256"})
            | {"source": "catalog", "fits": known.min_memory_gb <= round(memory_total / 1024**3)}
        )
    for model in installed.values():
        if model.source == "import":
            rows.append(
                {
                    "id": model.id,
                    "name": model.name,
                    "source": "import",
                    "size": model.size,
                    "context_limit": model.context_limit,
                }
            )
    helper = library.catalog.forecaster
    if helper:
        about = helper.model_dump(include={"id", "name", "repo", "size", "license", "license_url"})
        rows.append(about | {"source": "forecaster", "layers": None})
    for row in rows:
        row |= {"state": "not_installed", "progress": None, "error": None, "path": None}
        model, download = installed.get(row["id"]), library.downloads.get(row["id"])
        known = library.catalog.file(row["id"])
        if model:
            row["path"] = model.path
            row["layers"] = model.layers
            row["state"] = "ready" if Path(model.path).is_file() else "missing"
            if active["model_id"] == model.id and active["state"] != "unloaded":
                row["state"] = active["state"]
        if row["source"] == "forecaster" and (path := library.forecaster()):
            row |= {"path": str(path), "state": "ready"}
        if known and row["state"] in ("not_installed", "missing"):
            if download and download.state != "finished":
                speed = download.speed()
                row["state"] = download.state
                row["error"] = download.error.as_dict() if download.error else None
                row["progress"] = {
                    "done": download.done,
                    "speed": speed,
                    "seconds_left": (known.size - download.done) / speed if speed else None,
                }
            elif partial := library.partial_bytes(known):
                row["state"] = "paused"
                row["progress"] = {"done": partial, "speed": None, "seconds_left": None}
    used = sum(m.size for m in installed.values() if m.source == "catalog")
    return {
        "models": [r for r in rows if r["source"] != "forecaster"],
        "forecaster": next((r for r in rows if r["source"] == "forecaster"), None),
        "runtime": active,
        "recommended": best.id if best else None,
        "memory_total": memory_total,
        "folder": str(library.folder),
        "folder_is_default": library.folder == library.default_folder,
        "folder_free": _folder_free(library.folder),
        "folder_used": used + (helper.size if helper and library.forecaster() else 0),
    }


def model_routes(library: Library, runtime: Runtime) -> APIRouter:
    routes = APIRouter(prefix="/models")

    @routes.get("")
    def models() -> dict:
        return overview(library, runtime)

    @routes.post("/{model_id}/download", status_code=202)
    def download(model_id: str) -> None:
        library.download(model_id)

    @routes.post("/{model_id}/pause", status_code=204)
    def pause(model_id: str) -> None:
        library.pause(model_id)

    @routes.post("/{model_id}/cancel", status_code=204)
    def cancel(model_id: str) -> None:
        library.cancel(model_id)

    @routes.post("/{model_id}/load", status_code=202)
    def load(model_id: str, choice: LoadChoice) -> None:
        runtime.request_load(model_id, **choice.model_dump())

    @routes.delete("/{model_id}", status_code=204)
    def delete(model_id: str) -> None:
        if runtime.model_id == model_id:
            if runtime.busy:
                raise ModelError("busy")
            runtime.unload()
        library.delete(model_id)

    @routes.post("/unload", status_code=204)
    def unload() -> None:
        runtime.unload()

    @routes.post("/test")
    def test(choice: Test) -> dict:
        prompt = TEST_PROMPTS[choice.language]
        reply = runtime.chat([{"role": "user", "content": prompt}], max_tokens=200)
        return {
            "text": reply.text,
            "tokens": reply.tokens,
            "tokens_per_second": reply.tokens_per_second,
        }

    @routes.post("/import", status_code=201)
    def import_file(file: ImportFile) -> dict:
        return {"id": library.import_file(Path(file.path)).id}

    @routes.put("/folder", status_code=204)
    def folder(choice: Folder) -> None:
        library.set_folder(choice.path)

    return routes
