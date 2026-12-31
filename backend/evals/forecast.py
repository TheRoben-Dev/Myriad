"""Checks that a real model picks the right numbers to forecast, from tables that are made up.

Run from the backend folder, with the app closed. About a minute:
    uv run python -m evals.forecast --data-dir "$HOME/Library/Application Support/dev.roben.myriad" --model gemma-4-26b

With the forecasting model downloaded in the app, it is tested too. Nothing is saved.
"""

import argparse
import logging
import tempfile
import threading
import time
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from myriad.db import Database
from myriad.db.files import StoredFile
from myriad.db.store import Store
from myriad.files import tables
from myriad.forecast.chronos import Chronos
from myriad.forecast.methods import lightgbm
from myriad.inference.llama import LlamaBackend
from myriad.inference.runtime import Runtime
from myriad.models.catalog import load_catalog
from myriad.models.library import Library
from myriad.planning import series
from myriad.planning.pipeline import Pipeline

HERE = Path(__file__).parent


def bank(today: date, random) -> str:
    lines, day = ["date,amount,category"], today - timedelta(days=900)
    while day < today:
        lines.append(f"{day},{-random.integers(120, 600)},food")
        if day.day <= 2:
            lines += [f"{day},31500,salary", f"{day},-9800,rent"]
        if random.random() < 0.15:
            lines.append(f"{day},{-random.integers(200, 900)},restaurants")
        day += timedelta(days=int(random.integers(1, 3)))
    return "\n".join(lines) + "\n"


def saved(today: date, random) -> str:
    now = today.year * 12 + today.month - 2
    rows = [
        f"{n // 12}-{n % 12 + 1:02},{random.normal(8000, 900):.0f}"
        for n in range(now - 35, now + 1)
    ]
    return "month,saved\n" + "\n".join(rows) + "\n"


def scale(today: date, random) -> str:
    rows = [
        f"{today - timedelta(days=300 - n)},{86 - n * 0.012 + random.normal(0, 0.4):.1f},"
        f"{random.integers(3000, 14000)}"
        for n in range(300)
    ]
    return "day,weight_kg,steps\n" + "\n".join(rows) + "\n"


# The goal, its language, the table, and what the pick must be. None: nothing in the table decides the goal.
CASES = [
    ("Save 100 000 kr in 9 months", "en", saved, {"value_column": "saved", "counts": "total", "aim": 100_000}),
    ("Spara 60 000 kr på ett halvår", "sv", saved, {"value_column": "saved", "counts": "total", "aim": 60_000}),
    ("Weigh 78 kg in three months", "en", scale,
     {"value_column": "weight_kg", "counts": "level", "aim": 78, "direction": "at_most"}),
    ("Lägga högst 1 500 kr per månad på restauranger från i sommar", "sv", bank,
     {"only": "restaurants", "rows": "out", "counts": "level", "direction": "at_most"}),
    ("Learn to play five songs on the guitar by summer", "en", bank, None),
    ("Måla om köket innan påsk", "sv", scale, None),
]  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--engine-dir", type=Path, default=HERE.parents[1] / "vendor/engine")
    parser.add_argument("--model")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="   %(name)s: %(message)s")
    logging.getLogger("myriad.planning").setLevel(logging.DEBUG)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    db = Database(args.data_dir / "myriad.db")
    db.migrate()
    catalog = load_catalog()
    library = Library(Store(db), catalog, args.data_dir / "models")
    runtime = Runtime(
        LlamaBackend(args.engine_dir),
        library,
        catalog,
        unified=lambda: True,
        idle_seconds=lambda: 0,
    )
    models = {"lightgbm": lightgbm}
    if path := library.forecaster():
        chronos = Chronos.load(path)
        models["chronos"] = lambda history, steps, season: chronos.forecast(history, steps)
    print("Models to beat the simple methods:", ", ".join(models))
    today, passed = date.today(), 0
    try:
        if args.model:
            runtime.request_load(args.model)
        for number, (goal, language, table, expected) in enumerate(CASES):
            with tempfile.TemporaryDirectory() as folder:
                source, database = Path(folder) / "numbers.csv", Path(folder) / "tables.duckdb"
                source.write_text(table(today, np.random.default_rng(number)))
                about = tables.load(database, "numbers", f"read_csv({tables.literal(source)})")
                file = StoredFile(
                    id="1", name=source.name, size=1, changed_at="", added_at="", status="ready",
                    tables=[about],
                )  # fmt: skip

                def query(sql: str, at=database) -> list[tuple]:
                    return tables.query({"numbers": (at, "numbers")}, sql, 60_000)[1]

                pipeline = Pipeline(runtime, language, today, threading.Event(), lambda *_: None)
                _, understanding, facts = pipeline.understand(goal)
                understanding.currency = understanding.currency or "SEK"
                started = time.monotonic()
                found = pipeline.forecast(
                    understanding, facts, series.find([(file, query)], today), lambda: models
                )
                seconds = time.monotonic() - started
            if expected is None:
                good = not found
            else:
                good = bool(found) and all(getattr(found[0], k) == v for k, v in expected.items())
            passed += good
            print(f"{'PASS' if good else 'FAIL'} {goal} ({seconds:.0f} s)")
            for f in found:
                end = f.ahead[-1] if f.ahead else None
                print(
                    f"     {f.label}: {f.value_column}, only {f.only}, {f.rows}, {f.each_period} per "
                    f"{f.period}, {f.counts}, aim {f.aim} {f.direction} | {f.state}, {f.method}, "
                    f"{end and [round(x) for x in (end.low, end.middle, end.high)]} {f.unit}, {f.chance}"
                )
    finally:
        runtime.close()
    print(f"{passed} of {len(CASES)} passed")


if __name__ == "__main__":
    main()
