"""Checks that a real model picks the right numbers to forecast, from tables that are made up.

The file is searched for facts first, as in the app, because what was found there has misled the model.

Run from the backend folder, with the app closed. A few minutes:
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
from myriad.planning.evidence import Source
from myriad.planning.pipeline import Pipeline

from .run import copied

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


def shop(today: date, random) -> str:
    now = today.year * 12 + today.month - 2
    rows = [
        f"{n // 12}-{n % 12 + 1:02},{40_000 + 500 * k + random.normal(0, 2500):.0f},"
        f"{100 + 2 * k + random.integers(-9, 9)}"
        for k, n in enumerate(range(now - 35, now + 1))
    ]
    return "month,sales,orders\n" + "\n".join(rows) + "\n"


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
     {"only": ["restaurants"], "rows": "out", "each_period": "sum", "counts": "level", "aim": 1500}),
    ("Spend at most 1,500 kr a month on restaurants", "en", bank,
     {"only": ["restaurants"], "rows": "out", "each_period": "sum", "counts": "level", "aim": 1500}),
    ("Get our food costs, restaurants included, below 6 000 kr per month by June", "en", bank,
     {"only": ["food", "restaurants"], "rows": "out", "each_period": "sum", "aim": 6000}),
    ("Sälja för 65 000 kr per månad i webbutiken till hösten", "sv", shop,
     {"value_column": "sales", "each_period": "sum", "counts": "level", "aim": 65_000}),
    ("Get 220 orders a month in my web shop by the end of next year", "en", shop,
     {"value_column": "orders", "each_period": "sum", "counts": "level", "aim": 220}),
    ("Plan a trip to Rome in May for at most 20 000 kr", "en", bank, None),
    ("Learn to play five songs on the guitar by summer", "en", bank, None),
    ("Måla om köket innan påsk", "sv", bank, None),
    ("Måla om köket innan påsk", "sv", scale, None),
]  # fmt: skip


def picked_right(found: list, expected: dict | None) -> bool:
    if expected is None:
        return not found
    return bool(found) and all(
        (sorted(got) if isinstance(got := getattr(found[0], k), list) else got) == v
        for k, v in expected.items()
    )


def run(runtime: Runtime, goal: str, language: str, name: str, text: str, models: dict) -> list:
    today = date.today()
    with tempfile.TemporaryDirectory() as folder:
        path, database = Path(folder) / f"{name}.csv", Path(folder) / "tables.duckdb"
        path.write_text(text)
        about = tables.load(database, name, f"read_csv({tables.literal(path)})")
        file = StoredFile(
            id="1",
            name=path.name,
            size=1,
            changed_at="",
            added_at="",
            status="ready",
            tables=[about],
        )

        def query(sql: str, **limits) -> tuple[list[str], list[tuple]]:
            return tables.query({name: (database, name)}, sql, **limits)

        pipeline = Pipeline(runtime, language, today, threading.Event(), lambda *_: None)
        _, understanding, facts = pipeline.understand(goal)
        understanding.currency = understanding.currency or "SEK"
        found, _ = pipeline.search(understanding)(Source(file, [], query), facts)
        facts = [
            *({f.number: f for f in [*facts, *found]}).values()
        ]  # found holds only what changed
        # As if the user says yes to everything that was found.
        facts = [f.model_copy(update={"status": "known"}) if f.status == "unsure" else f
                 for f in facts]  # fmt: skip
        for f in facts:
            print(f"   {f.ref} {f.label} = {f.value} {f.unit} ({f.source}, {f.role})")
        found = series.find([(file, lambda sql: query(sql, rows_max=60_000)[1])], today)
        return pipeline.forecast(understanding, facts, found, lambda: models)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--engine-dir", type=Path, default=HERE.parents[1] / "vendor/engine")
    parser.add_argument("--model")
    parser.add_argument("--only", help="numbers of cases, such as 1,4")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="   %(name)s: %(message)s")
    logging.getLogger("myriad.planning").setLevel(logging.DEBUG)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    db = copied(args.data_dir)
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
    today, passed, tried = date.today(), 0, 0
    try:
        if args.model:
            runtime.request_load(args.model)
        for number, (goal, language, table, expected) in enumerate(CASES, 1):
            if args.only and str(number) not in args.only.split(","):
                continue
            tried += 1
            started = time.monotonic()
            try:
                found = run(
                    runtime,
                    goal,
                    language,
                    table.__name__,
                    table(today, np.random.default_rng(number)),
                    models,
                )
            except Exception as error:  # noqa: BLE001 - one bad case must not stop the rest
                print(f"FAIL {number}. {goal}: {type(error).__name__} {error}", flush=True)
                continue
            good = picked_right(found, expected)
            passed += good
            seconds = time.monotonic() - started
            print(f"{'PASS' if good else 'FAIL'} {number}. {goal} ({seconds:.0f} s)")
            for f in found:
                end = f.ahead[-1] if f.ahead else None
                print(
                    f"     {f.label}: {f.value_column}, only {f.only}, {f.rows}, {f.each_period} per "
                    f"{f.period}, {f.counts}, aim {f.aim} {f.direction}, so far {f.so_far} | {f.state}, "
                    f"{f.method}, {end and [round(x) for x in (end.low, end.middle, end.high)]} {f.unit}, "
                    f"{f.chance}",
                    flush=True,
                )
    finally:
        runtime.close()
    print(f"{passed} of {tried} passed")


if __name__ == "__main__":
    main()
