"""The list of models Myriad offers, and which one suits this computer."""

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

FILE = Path(__file__).parent.parent / "config" / "models.json"
MIB = 1024**2


class CatalogModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z0-9.\-]+$")
    name: str
    repo: str = Field(pattern=r"^[\w.\-]+/[\w.\-]+$")
    filename: str
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    size: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    license: str
    license_url: str
    context_limit: int = Field(gt=0)
    vision: bool
    tools: bool
    memory_mib: int = Field(gt=0)
    min_memory_gb: int = Field(gt=0)
    recommend_from_gb: int | None
    tested: Literal["loaded", "header"]

    @field_validator("filename")
    @classmethod
    def plain_filename(cls, value: str) -> str:
        if not re.fullmatch(r"[\w][\w.\-]*\.gguf", value):
            raise ValueError("must be a plain .gguf file name")
        return value

    @property
    def url(self) -> str:
        return f"https://huggingface.co/{self.repo}/resolve/{self.revision}/{self.filename}"


class Catalog(BaseModel):
    version: int
    checked: str
    engine: str
    models: list[CatalogModel]

    def find(self, model_id: str) -> CatalogModel | None:
        return next((m for m in self.models if m.id == model_id), None)


@lru_cache(maxsize=1)
def load_catalog(path: Path = FILE) -> Catalog:
    return Catalog(**json.loads(path.read_text(encoding="utf-8")))


def recommend(catalog: Catalog, memory_total: int) -> CatalogModel | None:
    """The most capable model that leaves room for other apps."""
    # Rounded, because some systems report slightly less than the installed amount.
    memory_gb = round(memory_total / 1024**3)
    fits = [
        m
        for m in catalog.models
        if m.recommend_from_gb is not None and m.recommend_from_gb <= memory_gb
    ]
    return max(fits, key=lambda m: m.recommend_from_gb, default=None)


def smaller_than(catalog: Catalog, memory_mib: int) -> CatalogModel | None:
    """The largest model that needs less memory than this."""
    smaller = [m for m in catalog.models if m.memory_mib < memory_mib]
    return max(smaller, key=lambda m: m.memory_mib, default=None)
