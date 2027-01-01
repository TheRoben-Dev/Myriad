"""Tables in DuckDB: loading, describing them, and running queries that a model wrote."""

import json
import math
import re
import threading
from pathlib import Path

import duckdb

from ..config.files import (
    CELL_SIZE,
    COLUMNS_MAX,
    QUERY_MEMORY,
    QUERY_ROWS,
    QUERY_SECONDS,
    SAMPLE_ROWS,
)

_OFFLINE = {"autoinstall_known_extensions": "false", "autoload_known_extensions": "false"}
_NUMBERS = (
    "INT", "BIGINT", "SMALLINT", "TINYINT", "HUGEINT", "UINTEGER", "UBIGINT", "DOUBLE", "FLOAT", "DECIMAL",
)  # fmt: skip
_SPACES = "[ \u00a0\u202f]"


class BadQuery(ValueError):
    """The text says what is wrong, for the model to correct."""


def quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def literal(text) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def table_name(text: str, taken=()) -> str:
    name = re.sub(r"\W+", "_", text.lower()).strip("_")[:40] or "table"
    name = f"t_{name}" if name[0].isdigit() else name
    number, result = 2, name
    while result in taken:
        result, number = f"{name}_{number}", number + 1
    return result


# Loading. This runs in the separate reading process.


def load(database: Path, name: str, source: str) -> dict:
    """Stores what `source` (a DuckDB table function) returns, and describes it."""
    with duckdb.connect(str(database), config=_OFFLINE) as db:
        db.execute(f"CREATE TABLE {quoted(name)} AS SELECT * FROM {source}")
        columns = db.execute(f"DESCRIBE {quoted(name)}").fetchall()
        if len(columns) > COLUMNS_MAX:
            raise ValueError("too many columns")
        for column, kind, *_ in columns:
            if kind == "VARCHAR":
                _tidy(db, name, column)
        return describe(db, name)


def _tidy(db, table: str, column: str) -> None:
    """`1 234,50 kr` becomes 1234.5 if every value in the column is written like that. `1,500` can
    mean two things, so a column with only such values stays as text."""
    t, c = quoted(table), quoted(column)
    bare = rf"regexp_replace(trim({c}), '(?i){_SPACES}*(kr|sek|eur|usd|€|\$|:-)$', '')"
    bare = f"regexp_replace({bare}, '{_SPACES}', '', 'g')"
    total, numbers, clear = db.execute(
        f"SELECT count(nullif(trim({c}), '')), "
        f"count(*) FILTER (regexp_full_match({bare}, '[-−]?\\d+([.,]\\d+)?')), "
        f"count(*) FILTER (regexp_full_match({bare}, '[-−]?\\d+([.,]\\d{{3}})?')) FROM {t}"
    ).fetchone()
    has_mark = db.execute(f"SELECT count(*) FROM {t} WHERE {bare} SIMILAR TO '.*[.,].*'").fetchone()
    if not total or numbers < total or (has_mark[0] and clear == total):
        return
    value = f"replace(replace({bare}, ',', '.'), '−', '-')"
    db.execute(f"UPDATE {t} SET {c} = nullif({value}, '')")
    db.execute(f"ALTER TABLE {t} ALTER {c} TYPE DOUBLE")


def _short(value):
    if isinstance(value, bool | int | float) or value is None:
        return value
    text = " ".join(str(value).split())
    return text if len(text) <= CELL_SIZE else text[: CELL_SIZE - 1] + "…"


def describe(db, name: str) -> dict:
    t = quoted(name)
    rows = db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
    columns = []
    for column, kind, *_ in db.execute(f"DESCRIBE {t}").fetchall():
        c = quoted(column)
        about = {"name": column, "type": kind}
        empty, different = db.execute(
            f"SELECT count(*) - count({c}), count(DISTINCT {c}) FROM {t}"
        ).fetchone()
        about |= {"empty": empty, "different": different}
        if kind.startswith(_NUMBERS) or kind.startswith(("DATE", "TIME")):
            low, high = db.execute(f"SELECT min({c}), max({c}) FROM {t}").fetchone()
            about |= {"min": _short(_plain(low)), "max": _short(_plain(high))}
            if kind.startswith(_NUMBERS):
                average = db.execute(f"SELECT avg({c}) FROM {t}").fetchone()[0]
                about["average"] = _plain(average)
        elif 0 < different <= 30:
            common = db.execute(
                f"SELECT {c} FROM {t} WHERE {c} IS NOT NULL GROUP BY 1 ORDER BY count(*) DESC, "
                "1 LIMIT 12"
            ).fetchall()
            about["common"] = [_short(_plain(v)) for (v,) in common]
        columns.append(about)
    sample = db.execute(f"SELECT * FROM {t} LIMIT {SAMPLE_ROWS}").fetchall()
    return {
        "name": name,
        "rows": rows,
        "columns": columns,
        "sample": [[_short(_plain(v)) for v in row] for row in sample],
    }


def _plain(value):
    """A value that JSON can hold."""
    if value is None or isinstance(value, bool | int | str):
        return value
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    return number if math.isfinite(number) else None


# Queries


def _check_tables(node, allowed: set[str], own: set[str]) -> None:
    """Only the project's tables, named without a schema. `own` are the query's WITH names."""
    if isinstance(node, list):
        for item in node:
            _check_tables(item, allowed, own)
        return
    if not isinstance(node, dict):
        return
    kind = node.get("type")
    if kind == "BASE_TABLE":
        name = node.get("table_name", "")
        if node.get("schema_name") or node.get("catalog_name") or name not in allowed | own:
            raise BadQuery(f"there is no table {name}")
    elif kind in ("TABLE_FUNCTION", "SHOW_REF"):
        raise BadQuery("only the listed tables can be used")
    for value in node.values():
        _check_tables(value, allowed, own)


def _with_names(node) -> set[str]:
    found = set()
    if isinstance(node, list):
        for item in node:
            found |= _with_names(item)
    elif isinstance(node, dict):
        for entry in (node.get("cte_map") or {}).get("map") or []:
            found.add(entry["key"])
        for value in node.values():
            found |= _with_names(value)
    return found


def query(
    tables: dict[str, tuple[Path, str]], sql: str, rows_max: int = QUERY_ROWS
) -> tuple[list[str], list[tuple]]:
    """Runs one SELECT. `tables` maps the name in the query to a database file and its table.

    Four things keep it harmless: the statement is checked before it runs, the files are opened
    read-only, DuckDB has no access to disk, network or extensions, and time and memory are limited.
    """
    if len(sql) > 4000:
        raise BadQuery("the query is too long")
    with duckdb.connect(":memory:", config=_OFFLINE) as db:
        try:
            statements = duckdb.extract_statements(sql)
        except duckdb.Error as error:
            raise BadQuery(_first_line(error)) from error
        if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
            raise BadQuery("only one SELECT is allowed")
        parsed = json.loads(
            db.execute("SELECT json_serialize_sql(?::VARCHAR)", [sql]).fetchone()[0]
        )
        if parsed.get("error"):
            raise BadQuery("only one SELECT is allowed")
        _check_tables(parsed["statements"], set(tables), _with_names(parsed["statements"]))

        files = {path: f"file_{n}" for n, path in enumerate({p for p, _ in tables.values()})}
        for path, alias in files.items():
            db.execute(f"ATTACH {literal(path)} AS {alias} (READ_ONLY)")
        for name, (path, original) in tables.items():
            db.execute(
                f"CREATE VIEW {quoted(name)} AS SELECT * FROM {files[path]}.main.{quoted(original)}"
            )
        db.execute(f"SET memory_limit = '{QUERY_MEMORY}'")
        db.execute("SET threads = 4")
        db.execute("SET temp_directory = ''")
        db.execute("SET enable_external_access = false")
        db.execute("SET lock_configuration = true")
        timer = threading.Timer(QUERY_SECONDS, db.interrupt)
        timer.start()
        try:
            result = db.execute(sql)
            names = [column[0] for column in result.description]
            rows = result.fetchmany(rows_max + 1)
        except duckdb.InterruptException as error:
            raise BadQuery("the query took too long") from error
        except duckdb.Error as error:
            raise BadQuery(_first_line(error)) from error
        finally:
            timer.cancel()
    if len(rows) > rows_max:
        raise BadQuery(f"the result has more than {rows_max} rows")
    return names, [tuple(_plain(v) for v in row) for row in rows]


def _first_line(error: Exception) -> str:
    return str(error).partition("\n")[0][:300]
