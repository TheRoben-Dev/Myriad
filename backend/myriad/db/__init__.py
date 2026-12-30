"""SQLite access with numbered, forward-only migrations."""

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS = Path(__file__).parent / "migrations"


class DatabaseTooNew(Exception):
    """The file was written by a newer version of Myriad."""


def load_migrations(folder: Path = MIGRATIONS) -> list[tuple[int, str]]:
    found = []
    for path in sorted(folder.glob("*.sql")):
        match = re.match(r"(\d+)_", path.name)
        if not match:
            raise ValueError(f"Migration file has no number: {path.name}")
        found.append((int(match[1]), path.read_text(encoding="utf-8")))
    if [n for n, _ in found] != list(range(1, len(found) + 1)):
        raise ValueError("Migrations must be numbered 1, 2, 3 without gaps")
    return found


class Database:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """One connection per use. Commits on success, rolls back on error."""
        conn = sqlite3.connect(self.path, timeout=10)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            with conn:
                yield conn
        finally:
            conn.close()

    def version(self) -> int:
        with self.connect() as conn:
            return conn.execute("PRAGMA user_version").fetchone()[0]

    def migrate(self, migrations: list[tuple[int, str]] | None = None) -> int:
        migrations = load_migrations() if migrations is None else migrations
        latest = len(migrations)
        current = self.version()
        if current > latest:
            raise DatabaseTooNew(f"Database version {current}, app supports up to {latest}")
        if 0 < current < latest:
            self._backup(current)
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            for number, sql in migrations[current:]:
                try:
                    # The version changes in the same transaction as the schema.
                    conn.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version = {number};\nCOMMIT;")
                except sqlite3.Error:
                    if conn.in_transaction:
                        conn.rollback()
                    raise
        return latest

    def _backup(self, version: int) -> None:
        target_path = self.path.with_name(f"{self.path.stem}.v{version}.backup.db")
        with self.connect() as source:
            target = sqlite3.connect(target_path)
            try:
                source.backup(target)
            finally:
                target.close()
