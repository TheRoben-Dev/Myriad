"""Queries for the user's files and the text in them."""

import json
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel

from . import Database


class StoredFile(BaseModel):
    id: str
    name: str
    size: int
    changed_at: str
    added_at: str
    status: Literal["reading", "ready", "failed"]
    error: str | None = None
    kind: Literal["tables", "document", "image"] | None = None
    tables: list[dict] = []
    notes: list[str] = []
    # How many of its parts the model has read. None until it has looked.
    searched: dict | None = None


class Passage(BaseModel):
    place: str
    where: str
    text: str
    scanned: bool


class FileStore:
    def __init__(self, db: Database):
        self.db = db

    def files(self, project_id: str) -> list[StoredFile]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM files WHERE project_id = ? ORDER BY added_at, id", (project_id,)
            ).fetchall()
        return [
            StoredFile(
                **{k: r[k] for k in ("id", "name", "size", "changed_at", "added_at", "status")},
                error=r["error"],
                kind=r["kind"],
                searched=json.loads(r["searched"]) if r["searched"] else None,
                **json.loads(r["content"] or "{}"),
            )
            for r in rows
        ]

    def add(self, project_id: str, file: StoredFile, sha256: str) -> bool:
        """False if the same content is there already. A failed one is replaced."""
        with self.db.connect() as conn:
            conn.execute(
                "DELETE FROM files WHERE project_id = ? AND sha256 = ? AND status = 'failed'",
                (project_id, sha256),
            )
            return bool(
                conn.execute(
                    "INSERT OR IGNORE INTO files (id, project_id, name, size, sha256, changed_at, "
                    "added_at, status) VALUES (?, ?, ?, ?, ?, ?, ?, 'reading')",
                    (
                        file.id,
                        project_id,
                        file.name,
                        file.size,
                        sha256,
                        file.changed_at,
                        datetime.now(UTC).isoformat(),
                    ),
                ).rowcount
            )

    def finish(self, file_id: str, content: dict) -> None:
        """Stores what the reader found. Does nothing if the file was removed meanwhile."""
        with self.db.connect() as conn:
            if error := content.get("error"):
                conn.execute(
                    "UPDATE files SET status = 'failed', error = ? WHERE id = ?", (error, file_id)
                )
                return
            stored = json.dumps({"tables": content["tables"], "notes": content["notes"]})
            found = conn.execute(
                "UPDATE files SET status = 'ready', kind = ?, content = ? WHERE id = ?",
                (content["kind"], stored, file_id),
            ).rowcount
            if found:
                conn.executemany(
                    "INSERT INTO passages (file_id, number, place, place_name, scanned, content) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    [
                        (file_id, n, p["place"], p["where"], int(p["scanned"]), p["text"])
                        for n, p in enumerate(content["passages"])
                    ],
                )

    def interrupted(self) -> None:
        """Files that were being read when Myriad stopped."""
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE files SET status = 'failed', error = 'interrupted' WHERE status = 'reading'"
            )

    def passages(self, file_id: str) -> list[Passage]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT place, place_name, content, scanned FROM passages WHERE file_id = ? "
                "ORDER BY number",
                (file_id,),
            ).fetchall()
        return [Passage(place=r[0], where=r[1], text=r[2], scanned=bool(r[3])) for r in rows]

    def set_searched(self, file_id: str, searched: dict | None) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE files SET searched = ? WHERE id = ?",
                (json.dumps(searched) if searched else None, file_id),
            )

    def remove(self, project_id: str, file_id: str) -> bool:
        with self.db.connect() as conn:
            return bool(
                conn.execute(
                    "DELETE FROM files WHERE project_id = ? AND id = ?", (project_id, file_id)
                ).rowcount
            )
