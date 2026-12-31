"""The route that saves a plan where the user chose in the save window."""

from pathlib import Path

from fastapi import APIRouter
from pydantic import BaseModel

from ..export import Document, Kind, save


class Export(BaseModel):
    path: Path
    kind: Kind
    document: Document


def export_routes() -> APIRouter:
    routes = APIRouter()

    @routes.post("/export")
    def export(wanted: Export) -> dict:
        return {"path": str(save(wanted.document, wanted.path, wanted.kind))}

    return routes
