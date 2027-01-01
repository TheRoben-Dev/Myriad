"""One model call that must return a given shape. Bad answers are sent back for repair."""

import json
import logging
import re
import threading
from collections.abc import Callable

from pydantic import ValidationError

from ..config.estimates import REPAIRS
from ..inference.base import Cancelled
from ..inference.runtime import Runtime
from ..models import ModelError
from .schemas import Answer

# "(F3)" or "(F1, F2)" after a statement helps the model, but means nothing to the user.
_FACT_NAMES = re.compile(r"\s*\((?:F\d+(?:\s*(?:,|and|och|&)\s*)?)+\)")

log = logging.getLogger("myriad.planning")


def grammar(model: type[Answer]) -> dict:
    """The JSON schema for the engine. Text lengths are left out, because the engine would enforce
    them by cutting sentences in half. They are checked afterwards instead."""

    def clean(node):
        if isinstance(node, dict):
            return {
                k: clean(v)
                for k, v in node.items()
                if not (
                    k in ("minLength", "maxLength", "title", "description")
                    and not isinstance(v, dict)
                )
            }
        return [clean(v) for v in node] if isinstance(node, list) else node

    return clean(model.model_json_schema())


def _empty(answer: Answer) -> list[str]:
    return [
        f"{name} is empty"
        for name, value in _fields(answer)
        if isinstance(value, str) and value.strip().lower() in ("null", "none", "n/a", "other")
    ]


def _fields(value, name=""):
    if isinstance(value, Answer):
        for field in type(value).model_fields:
            # These are choices from a list or may be empty.
            if field not in (
                "harm",
                "role",
                "kind",
                "input",
                "unit",
                "cost_fact",
                "pays_for",
                "way_around",
                "urgent_safety",
                "do_nothing",
                "answers",
                "sql",
                "formula",
                "aim",
                "known_from",
                "options",
                "place",
                "only",
                "so_far",
            ):
                yield from _fields(getattr(value, field), f"{name}.{field}".strip("."))
    elif isinstance(value, list):
        for number, item in enumerate(value, 1):
            yield from _fields(item, f"{name}.{number}")
    else:
        yield name, value


def _write_out(value, names: dict[str, str]):
    def written(text: str) -> str:
        # Small models write "_100_000" for 100 000.
        text = re.sub(r"(?<=\d)_(?=\d{3})", " ", re.sub(r"\b_(?=\d)", "", text))
        for name, known in names.items():
            # The model may have written the unit after the name already.
            unit, _, period = known.partition(" ")[2].partition(" per ")
            # Or a part of it, as in "F3 minutes" or "F3 each week" for 3 minutes per week.
            again = rf"(?: {re.escape(unit)}(?!\w))?" if unit else ""
            if period:
                again += (
                    rf"(?: (?:per|each|every|an?|varje|i) {re.escape(period)}(?:en|n|et)?(?!\w))?"
                )
            text = re.sub(rf"\b{name}\b{again}", lambda _, v=known: v, text)
        return text

    for field in type(value).model_fields:
        old = getattr(value, field)
        if isinstance(old, Answer):
            _write_out(old, names)
        elif isinstance(old, list) and field != "only":
            for item in old:
                if isinstance(item, Answer):
                    _write_out(item, names)
            setattr(value, field, [written(i) if isinstance(i, str) else i for i in old])
        elif isinstance(old, str) and field not in (
            "cost_fact",
            "needed",
            "available",
            "answers",
            "sql",
            "formula",
            "aim",
            "known_from",
            "rate",
            "about",
            "series",
            "only",
            "so_far",
        ):
            setattr(value, field, written(old))


def ask[T: Answer](
    runtime: Runtime,
    step: str,
    system: str,
    user: str,
    shape: type[T],
    *,
    check: Callable[[T], list[str]] = lambda _: [],
    wording: Callable[[T], list[str]] = lambda _: [],
    without: Callable[[T], None] = lambda _: None,
    names: dict[str, str] | None = None,
    max_tokens: int = 1500,
    cancelled: threading.Event | None = None,
) -> T:
    """`check` returns what is wrong with an answer that has the right shape. `wording` does too, but
    is not worth failing for, so the last try is accepted anyway. `without` removes the parts of the
    last try that are wrong, and what is left is checked again. `names` are replaced
    in its texts, so that "raise it from F2" becomes "raise it from 25 km per week"."""
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    for attempt in range(1 + REPAIRS):
        if cancelled and cancelled.is_set():
            raise Cancelled
        reply = runtime.chat(
            messages,
            max_tokens=max_tokens,
            schema=grammar(shape),
            # The same facts should give the same answer. A repair needs some variation.
            temperature=0.0 if attempt == 0 else 0.5,
            cancelled=cancelled,
        )
        if not reply.finished:
            problems = ["The answer was too long and was cut off. Write less."]
        else:
            try:
                answer = shape.model_validate_json(_FACT_NAMES.sub("", reply.text))
                _write_out(answer, names or {})
                if attempt == REPAIRS:
                    without(answer)
                problems = _empty(answer) + check(answer)
                if problems or attempt < REPAIRS:
                    problems += wording(answer)
                if not problems:
                    return answer
            except ValidationError as error:
                problems = [
                    f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()[:5]
                ]
            except json.JSONDecodeError as error:
                problems = [str(error)]
        # Only counted, never quoted: the log must not contain what the user wrote.
        log.info("%s: attempt %d had %d problem(s)", step, attempt + 1, len(problems))
        log.debug("%s: %s", step, problems)  # Only switched on by the evaluation script.
        messages = [
            *messages[:2],
            {"role": "assistant", "content": reply.text},
            {
                "role": "user",
                "content": "Correct these problems and return the whole answer again:\n- "
                + "\n- ".join(problems[:8]),
            },
        ]
    raise ModelError("bad_answer", step)
