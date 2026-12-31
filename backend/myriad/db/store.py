"""Queries for settings and projects."""

import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ..config.memory import IDLE_MINUTES_DEFAULT
from . import Database


class CustomSource(BaseModel):
    """A web address of the user's own that answers with JSON, and which value to take from it. The key
    is never here, only that there is one."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9]{8,32}$")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]
    url: str = Field(max_length=1000)
    # The way to the value, such as ["prices", 0, "amount"]. -1 is the last in a list.
    path: list[str | int] = Field(min_length=0, max_length=20)
    day_path: list[str | int] | None = Field(default=None, max_length=20)
    unit: str | None = Field(default=None, max_length=40)
    # Where the key is sent. In the address, it takes the place of {key}.
    key_in: Literal["header", "address"] | None = None
    header: str = Field(default="Authorization", pattern=r"^[A-Za-z][A-Za-z0-9-]{0,60}$")
    local: bool = False  # on this computer or the home network, and the user has allowed that


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme: Literal["system", "light", "dark"] = "system"
    language: Literal["system", "en", "sv"] = "system"
    idle_minutes: int = Field(default=IDLE_MINUTES_DEFAULT, ge=0, le=1440)
    # Live data from the internet. Downloading a model is something the user starts, and not a part.
    network: Literal["offline", "ask", "automatic"] = "ask"
    search: Literal["searxng", "brave"] | None = None
    searxng_url: str | None = Field(default=None, max_length=300)
    # Local addresses are blocked for everything else.
    searxng_local: bool = False
    # What Myriad may use from earlier goals. All of it stays on this computer.
    learn: list[Literal["ranges", "rates", "lessons"]] = ["ranges", "rates", "lessons"]
    # Which services have a key in the keychain. The keys themselves are never stored here, and this
    # list cannot be changed through the settings.
    keys_saved: list[str] = []
    # Also only changed in its own place, because each one is checked first.
    custom: list[CustomSource] = []


Goal = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10_000)]


class NewProject(BaseModel):
    goal: Goal = Field(description="What the user wants to achieve, in their own words")


class Project(BaseModel):
    id: str
    goal: str
    created_at: datetime
    updated_at: datetime
    stage: str = "new"
    verdict: str | None = None  # from the latest plan
    flagged: bool = False  # a watched value has reached its limit, and the user has not decided yet
    track: dict | None = None  # how far the user has come with the plan, see planning/tracking.py


class InstalledModel(BaseModel):
    id: str
    source: Literal["catalog", "import"]
    name: str
    path: str
    size: int
    layers: int | None
    context_limit: int | None
    added_at: datetime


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
        values = settings.model_dump(exclude={"keys_saved", "custom"})
        with self.db.connect() as conn:
            conn.executemany(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                [(k, json.dumps(v)) for k, v in values.items()],
            )
        return self.settings()

    def key_saved(self, name: str, saved: bool) -> None:
        names = set(self.settings().keys_saved) - {name} | ({name} if saved else set())
        self.set_value("keys_saved", sorted(names))

    def save_custom(self, sources: list[CustomSource]) -> None:
        self.set_value("custom", [s.model_dump() for s in sources])

    def projects(self) -> list[Project]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT id, goal, created_at, updated_at, stage, "
                "(SELECT verdict FROM plans WHERE project_id = projects.id "
                "ORDER BY version DESC LIMIT 1) AS verdict, "
                "EXISTS (SELECT 1 FROM watches WHERE project_id = projects.id "
                "AND state = 'crossed') AS flagged "
                "FROM projects ORDER BY updated_at DESC, id"
            ).fetchall()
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

    # Choices the app keeps for itself. They share the settings table but are not in `Settings`,
    # so saving the settings screen cannot overwrite them.
    def value(self, key: Literal["models_folder", "active_model"]) -> str | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else None

    def set_value(
        self,
        key: Literal["models_folder", "active_model", "keys_saved", "custom"],
        value: str | list | None,
    ) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value)),
            )

    def models(self) -> list[InstalledModel]:
        with self.db.connect() as conn:
            rows = conn.execute("SELECT * FROM models ORDER BY added_at, id").fetchall()
        return [InstalledModel(**dict(r)) for r in rows]

    def add_model(self, model: InstalledModel) -> None:
        row = model.model_dump() | {"added_at": model.added_at.isoformat()}
        with self.db.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO models "
                "(id, source, name, path, size, layers, context_limit, added_at) VALUES "
                "(:id, :source, :name, :path, :size, :layers, :context_limit, :added_at)",
                row,
            )

    def remove_model(self, model_id: str) -> None:
        with self.db.connect() as conn:
            conn.execute("DELETE FROM models WHERE id = ?", (model_id,))
