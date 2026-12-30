"""Queries for settings and projects."""

import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import Database


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme: Literal["system", "light", "dark"] = "system"
    language: Literal["system", "en", "sv"] = "system"


Goal = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10_000)]


class NewProject(BaseModel):
    goal: Goal = Field(description="What the user wants to achieve, in their own words")


class Project(BaseModel):
    id: str
    goal: str
    created_at: datetime
    updated_at: datetime


class Store:
    def __init__(self, db: Database):
        self.db = db

    def settings(self) -> Settings:
        with self.db.connect() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
        known = {
            r["key"]: json.loads(r["value"]) for r in rows if r["key"] in Settings.model_fields
        }
        return Settings(**known)

    def save_settings(self, settings: Settings) -> Settings:
        with self.db.connect() as conn:
            conn.executemany(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                [(k, json.dumps(v)) for k, v in settings.model_dump().items()],
            )
        return settings

    def projects(self) -> list[Project]:
        with self.db.connect() as conn:
            rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC, id").fetchall()
        return [Project(**dict(r)) for r in rows]

    def create_project(self, new: NewProject) -> Project:
        now = datetime.now(UTC)
        project = Project(id=uuid.uuid4().hex, goal=new.goal, created_at=now, updated_at=now)
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO projects (id, goal, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (project.id, project.goal, now.isoformat(), now.isoformat()),
            )
        return project

    def delete_project(self, project_id: str) -> bool:
        with self.db.connect() as conn:
            return conn.execute("DELETE FROM projects WHERE id = ?", (project_id,)).rowcount > 0
