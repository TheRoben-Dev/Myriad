import sqlite3

import pytest

from myriad.db import Database, DatabaseTooNew, load_migrations
from myriad.db.store import NewProject, Settings, Store


def test_migrations_run_once(tmp_path):
    db = Database(tmp_path / "a.db")
    latest = db.migrate()
    assert latest == len(load_migrations()) == db.version()
    assert db.migrate() == latest


def test_failed_migration_changes_nothing(tmp_path):
    db = Database(tmp_path / "a.db")
    first = (1, "CREATE TABLE one (x INTEGER);")
    db.migrate([first])
    broken = (2, "CREATE TABLE two (x INTEGER); CREATE TABLE one (x INTEGER);")
    with pytest.raises(sqlite3.Error):
        db.migrate([first, broken])
    assert db.version() == 1
    with db.connect() as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master")]
    assert tables == ["one"]
    assert (tmp_path / "a.v1.backup.db").exists()


def test_newer_database_is_refused_and_untouched(tmp_path):
    db = Database(tmp_path / "a.db")
    with db.connect() as conn:
        conn.execute("PRAGMA user_version = 99")
    with pytest.raises(DatabaseTooNew):
        db.migrate()
    assert db.version() == 99


def test_data_survives_reopening(tmp_path):
    path = tmp_path / "a.db"
    Database(path).migrate()
    store = Store(Database(path))
    assert store.settings() == Settings()
    store.save_settings(Settings(theme="dark", language="sv"))
    project = store.create_project(NewProject(goal="  Springa ett maraton  "))
    again = Store(Database(path))
    assert again.settings().language == "sv"
    assert again.projects() == [project]
    assert project.goal == "Springa ett maraton"
    assert again.delete_project(project.id)
    assert not again.delete_project(project.id)


def test_old_predictions_are_kept(tmp_path):
    db = Database(tmp_path / "a.db")
    migrations = load_migrations()
    db.migrate(migrations[:5])
    project = Store(db).create_project(NewProject(goal="Learn to sail")).id
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO plans VALUES ('p', ?, 1, 'm', 'feasible', '{}', '2026-12-30')",
            (str(project),),
        )
        conn.execute(
            "INSERT INTO predictions (plan_id, kind, subject, source, low, high, unit) "
            "VALUES ('p', 'total_days', 'Learn to sail', 'estimate', 2, 14, 'days')"
        )
    db.migrate(migrations)
    with db.connect() as conn:
        row = dict(conn.execute("SELECT * FROM predictions").fetchone())
    # An old range held the outer limits, so it has no coverage.
    assert (row["way"], row["low"], row["high"], row["coverage"]) == (0, 2, 14, None)
