"""Runs the planning pipeline on realistic goals with a real model.

    uv run python -m evals.run --data-dir DIR [--model ID] [--only id,id] [--out FILE]

The data folder must know the model already. The model itself plays the user and answers questions
from the case's persona.
"""

import argparse
import json
import logging
import sqlite3
import tempfile
import threading
import time
from contextlib import closing
from datetime import date
from pathlib import Path

from myriad.db import Database
from myriad.db.store import Store
from myriad.inference.llama import LlamaBackend
from myriad.inference.runtime import Runtime
from myriad.models.catalog import load_catalog
from myriad.models.library import Library
from myriad.planning.ask import ask
from myriad.planning.numbers import numbers_in, percentages
from myriad.planning.pipeline import Pipeline, _shown_in
from myriad.planning.schemas import Answer, Fact

HERE = Path(__file__).parent


class UserReply(Answer):
    # The answer comes first, so that the model has looked for it before it says that it is known.
    text: str
    number: float | None
    not_in_description: bool


def reply_as_user(runtime: Runtime, persona: str, fact: Fact) -> Fact:
    question = f"{fact.label}\nInput: {fact.input}, unit {fact.unit}, options {fact.options}"
    answer = ask(
        runtime,
        "user",
        "You play a user who is asked questions. Answer only from the description. If it does not "
        "say anything about it, not_in_description is true. Draw obvious conclusions: healthy means no "
        "injuries, and a bit curious means a little interest. Answer the part you know. For a choice, copy one option exactly. For a number, fill in number "
        "in the asked unit. For a date, use YYYY-MM-DD.",
        f"Today is {date.today()}.\n<description>\n{persona}\n</description>\n{question}",
        UserReply,
    )
    value = answer.number if fact.input == "number" else answer.text
    if fact.input == "number" and value is None and len(found := numbers_in(answer.text)) == 1:
        value = found.pop()  # it sometimes writes the number in the text only
    if fact.input == "choice" and value not in fact.options:
        value = None
    known = not answer.not_in_description and value not in (None, "")
    return fact.model_copy(
        update={"status": "known" if known else "unknown", "value": value if known else None}
    )


def copied(data_dir: Path) -> Database:
    """The list of models from a copy. Updating the app's own database here would lock out an older app."""
    copy = Path(tempfile.mkdtemp()) / "myriad.db"
    if (data_dir / "myriad.db").exists():
        with (
            closing(sqlite3.connect(data_dir / "myriad.db")) as source,
            closing(sqlite3.connect(copy)) as target,
        ):
            source.backup(target)
    db = Database(copy)
    db.migrate()
    return db


def run_case(runtime: Runtime, case: dict, result: dict) -> None:
    today, started, times = date.today(), time.monotonic(), []
    pipeline = Pipeline(
        runtime, case["language"], today, threading.Event(),
        lambda step, *part: times.append((step, *part, round(time.monotonic() - started, 1))),
    )  # fmt: skip
    parsed, understanding, facts = pipeline.understand(case["goal"])
    understanding.currency = understanding.currency or "SEK"
    if "matters" in case:  # what the user adds in the form
        understanding.matters = case["matters"]
    result |= {"understanding": understanding.model_dump(mode="json"), "harm": parsed.harm}
    if parsed.harm != "none":
        result |= {"verdict": "declined", "seconds": round(time.monotonic() - started)}
        return
    result["times"] = times
    rounds = 0
    while not pipeline.early_verdict(understanding, []) and (
        new := pipeline.questions(understanding, facts, goal=case["goal"])
    ):
        rounds += 1
        result["facts"] = facts
        facts += [reply_as_user(runtime, case["persona"], f) for f in new]
    result |= {"rounds": rounds, "facts": [f.model_dump() for f in facts]}
    checks = pipeline.checks(understanding, facts)
    early = pipeline.early_verdict(understanding, checks)
    result["checks"] = [c.model_dump() for c in checks]
    if early:
        result |= {"verdict": early.code, "early": early.model_dump()}
    else:
        plan = pipeline.plan(understanding, facts, checks)
        result |= {
            "verdict": plan.verdict.code,
            "choice": plan.verdict.choice,
            "plan": plan.model_dump(mode="json"),
        }
        everything = [plan.summary or "", plan.do_nothing or ""]
        for way in (plan, *plan.others):
            everything += [way.title, way.approach, way.best_if or ""]
            everything += [t for s in way.steps for t in (s.action, s.reason, s.done_when)]
            everything += [t for r in way.risks for t in (r.description, r.cause, r.fallback)]
        published = _shown_in(plan.rates)
        result["percentages"] = [
            p for t in everything for p in percentages(t) if not numbers_in(p) <= published
        ]
        # For reading: how different the ways are, and what the simulation made of them.
        result["ways"] = [
            {
                "title": way.title,
                "approach": way.approach,
                "days": [way.total_days.low, way.total_days.high],
                "cost": [way.total_cost.low, way.total_cost.high],
                "chance": way.chance and [way.chance.level_low, way.chance.level_high],
            }
            for way in (plan, *plan.others)
        ]
    result["seconds"] = round(time.monotonic() - started)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--engine-dir", type=Path, default=HERE.parents[1] / "vendor/engine")
    parser.add_argument("--model")
    parser.add_argument("--only")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="   %(name)s: %(message)s")
    logging.getLogger("myriad.planning").setLevel(logging.DEBUG)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    db = copied(args.data_dir)
    store, catalog = Store(db), load_catalog()
    runtime = Runtime(
        LlamaBackend(args.engine_dir), Library(store, catalog, args.data_dir / "models"), catalog,
        unified=lambda: True, idle_seconds=lambda: 0,
    )  # fmt: skip
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
    if args.only:
        cases = [c for c in cases if c["id"] in args.only.split(",")]
    results = []
    try:
        if args.model:
            runtime.request_load(args.model)
        for case in cases:
            result = {"id": case["id"], "expect": case["expect"]}
            try:
                run_case(runtime, case, result)
            except Exception as error:  # noqa: BLE001 - one bad case must not stop the rest
                result["verdict"] = f"error: {error}"
            stakes = result.get("understanding", {}).get("stakes", [])
            passed = (
                result["verdict"] in case["expect"]
                and not result.get("percentages")
                and case.get("choice", "") in (result.get("choice") or "").lower()
                and not any(
                    words in json.dumps(result.get("plan", {}), ensure_ascii=False)
                    for words in case.get("never", [])
                )
                and case.get("stakes", "") in ["", *stakes]
            )
            results.append(result | {"passed": passed})
            print(
                f"{'PASS' if passed else 'FAIL'} {case['id']}: {result['verdict']} "
                f"(expected {'/'.join(case['expect'])}), {result.get('seconds')} s, "
                f"{sum(f['source'] == 'answer' for f in result.get('facts', []))} questions, "
                f"{len(result.get('ways', []))} plans",
                flush=True,
            )
            if args.out:
                args.out.write_text(json.dumps(results, indent=1, ensure_ascii=False, default=vars))
    finally:
        runtime.close()
    print(f"{sum(r['passed'] for r in results)} of {len(results)} passed")


if __name__ == "__main__":
    main()
