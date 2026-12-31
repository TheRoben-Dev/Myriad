"""All arithmetic behind a plan. Nothing in this file asks a model."""

import ast
import calendar
import math
import re
from datetime import date, timedelta

from ..config.estimates import CONVERSIONS, COSTS, DURATIONS, LIKELIHOODS, REST_OF_TODAY
from .rates import likelihood
from .schemas import (
    BaseRate,
    CalculatedAmount,
    Check,
    Deadline,
    Effect,
    Fact,
    Likelihood,
    PlannedStep,
    ProposedAmount,
    ProposedCheck,
    Range,
    Risk,
    RiskSize,
    Step,
)
from .units import Amount, amount


def deadline_date(deadline: Deadline, today: date) -> date | None:
    """The date a deadline means. Relative ones, such as `in six months`, are calculated here."""
    if deadline.kind == "date" and deadline.date:
        return date.fromisoformat(deadline.date)
    if deadline.kind == "from_now" and deadline.amount and deadline.unit:
        amount = deadline.amount
        if deadline.unit in ("days", "weeks"):
            return today + timedelta(days=round(amount * (7 if deadline.unit == "weeks" else 1)))
        months = round(amount * (12 if deadline.unit == "years" else 1))
        year, month = divmod(today.year * 12 + today.month - 1 + months, 12)
        last = calendar.monthrange(year, month + 1)[1]
        return date(year, month + 1, min(today.day, last))
    return None


def time_left(deadline: date | None, today: date) -> float | None:
    """Days until the end of the deadline. A deadline today still leaves the rest of the day."""
    if not deadline:
        return None
    return (deadline - today).days or REST_OF_TODAY


# Ranges


def size(low: float, high: float) -> Range:
    # The middle of a wide range is taken by ratio: between 10 and 1000 it is 100, not 505.
    return Range(low=low, high=high, typical=math.sqrt(low * high), source="estimate")


def exactly(value: float) -> Range:
    return Range(low=value, high=value, typical=value, source="calculated")


def cost_facts(step: PlannedStep) -> list[str]:
    """One fact, or several offers for the same thing, such as "F3, F4"."""
    return re.findall(r"F\d+", step.cost_fact or "")


def _cost(step: PlannedStep, known: dict) -> Range:
    if prices := [known[ref] for ref in cost_facts(step)]:
        if min(prices) == max(prices):
            return exactly(prices[0])
        # Offers from several shops, and none is chosen yet.
        return size(min(prices), max(prices)).model_copy(update={"source": "data"})
    return size(*COSTS[step.cost]) if step.pays_for else size(0, 0)


_SHORT = re.compile(
    r"\b(?:budget\w*|money|savings|capital|funds?|funding|afford|pengar\w*|kapital\w*|spar\w*|medel|råd)\b",
    re.IGNORECASE,
)
_NEW = re.compile(
    r"\b(?:hidden|unexpected|unforeseen|extra|additional|delay\w*|late|weather|permits?|increas\w*|"
    r"ris(?:e|es|ing)|repairs?|dol(?:d|da|t)|oväntad\w*|oförutsed\w*|försen\w*|sen|sena|väd(?:er|ret)|"
    r"tillstånd\w*|ökar|ökad\w*|stiger|höj\w*|reparation\w*|tillkommande)\b",
    re.IGNORECASE,
)


_DEADLINE = r"(?:deadline\w*|due date|sista dag\w*|slutdatum\w*|in time\b|on time\b|i tid\b|\d{4}-\d\d-\d\d)"
_FAILS = (
    r"\b(?:cannot|can't|can not|not|won't|fail\w*|miss(?:es|ing|ed)?|prevent\w*|unable|too late|past|beyond|after|"
    r"inte|miss(?:ar|as|a)|misslyck\w*|hindra\w*|för sent?|efter|förbi|bortom)\b"
)
_LATE = re.compile(
    rf"{_FAILS}[^.!?]{{0,90}}?\b{_DEADLINE}|\b{_DEADLINE}[^.!?]{{0,20}}?"
    r"\b(?:is missed|is not met|passes|missas|överskrids|passeras|hålls inte|spricker)\b",
    re.IGNORECASE,
)
_WEEKDAYS = ("monday|måndag", "tuesday|tisdag", "wednesday|onsdag", "thursday|torsdag",
             "friday|fredag", "saturday|lördag", "sunday|söndag")  # fmt: skip
_MONTHS = ("january|januari", "february|februari", "march|mars", "april", "may|maj", "june|juni",
           "july|juli", "august|augusti", "september", "october|oktober", "november", "december")  # fmt: skip


def _names_of(deadline: date, today: date) -> str:
    """The words that mean the day of the deadline, seen from today."""
    month = f"(?:{_MONTHS[deadline.month - 1]})"
    names = [rf"{deadline.day}(?:st|nd|rd|th|:?e)?(?: of)? {month}", rf"{month} {deadline.day}"]
    left = (deadline - today).days
    if 0 <= left <= 7:
        # Further away, a weekday can be any week's.
        names.append(rf"(?:{_WEEKDAYS[deadline.weekday()]})(?:en|s)?")
    if left == 0:
        names.append(r"today|tonight|closing time|i ?dag|i ?kväll|stängning\w*|stängningsdags")
    if left == 1:
        names.append(r"tomorrow|i ?morgon")
    return "|".join(names)


def misses_deadline(text: str, deadline: date | None = None, today: date | None = None) -> bool:
    """Whether a risk says that the deadline is missed. With the dates, "before Saturday" counts too, if
    that is the deadline."""
    if _LATE.search(text):
        return True
    if not deadline or not today:
        return False
    before = r"\b(?:before|by|until|till|in time for|innan|före|senast|tills)\b(?: \w+)?"
    when = rf"{before} (?:{_names_of(deadline, today)})\b"
    if deadline == today:
        when += r"|\b(?:today|tonight|i ?dag|i ?kväll)\b"  # "you do not get there today"
    return bool(re.search(rf"{_FAILS}[^.!?]{{0,90}}?(?:{when})", text, re.IGNORECASE))


def _repeats_budget(risk: Risk) -> bool:
    """The model marks too much as a mere shortage, so its words must say the same."""
    return bool(_SHORT.search(risk.description)) and not _NEW.search(
        f"{risk.description} {risk.cause}"
    )


_YOU = re.compile(r"\s*(?:you|du)\b", re.IGNORECASE)
_BECAUSE = re.compile(
    r"\b(?:because|due to|since|as the|owing to|på grund av|eftersom|för att|då)\b", re.IGNORECASE
)
_NO_TIME = re.compile(
    r"\bhinner (?:\w+ )?(?:inte|ej)\b|\b(?:tiden|tid) räcker inte\b|\bhar inte tid\b|"
    r"\brun(?:s|ning)? out of time\b|\b(?:no|not (?:have )?enough) time\b|"
    r"\b(?:do not|don't|cannot|can't) (?:make it|manage)\b",
    re.IGNORECASE,
)


def only_repeats_deadline(risk: Risk, deadline: date, today: date) -> bool:
    """ "You do not buy the present before Saturday" names no cause, only that the time runs out. When the
    steps take far less than the time that is left, they have answered that already."""
    text = risk.description
    if not _YOU.match(text) or _BECAUSE.search(text):
        return False
    return bool(_NO_TIME.search(text)) or misses_deadline(text, deadline, today)


def plenty_of_time(steps: list[Step], days_left: float | None) -> bool:
    """Even one after another and at their slowest, the steps take less than a quarter of the time."""
    return days_left is not None and sum(s.days.high for s in steps) < days_left / 4


def effects(
    sizes: list[RiskSize],
    risks: list[Risk],
    rates: dict[int, BaseRate],
    deadline: date | None = None,
    today: date | None = None,
) -> list[Effect]:
    """What each risk does to the plan, in the order of the risks. `rates` are published ones, by the
    number of the risk."""
    found = {s.risk: s for s in sizes}
    result = []
    for n, risk in enumerate(risks, 1):
        chosen = found.get(n)
        what = chosen.effect if chosen else "neither"
        if chosen and chosen.only_too_little_money and _repeats_budget(risk):
            # That shows when the plan is compared with the budget. A cost of its own would count twice.
            what = (
                "delay"
                if what == "delay_and_cost"
                else "neither"
                if what in ("cost", "stops")
                else what
            )
        late = misses_deadline(risk.description, deadline, today)
        delay = DURATIONS[chosen.delay] if what in ("delay", "delay_and_cost") else None
        if late and delay and delay[0] < DURATIONS["days"][0]:
            delay = DURATIONS["days"]  # nobody misses a deadline by some minutes
        low, high = LIKELIHOODS[risk.likelihood]
        chance = Likelihood(low=low, high=high, source="estimate")
        result.append(
            Effect(
                stops=what == "stops",
                misses_deadline=late,
                days=size(*delay) if delay else None,
                cost=size(*COSTS[chosen.cost]) if what in ("cost", "delay_and_cost") else None,
                chance=likelihood(rates[n]) if n in rates else chance,
                same_cause_as=chosen.same_cause_as if chosen else None,
            )
        )
    return result


def steps_with_ranges(planned: list[PlannedStep], facts: list[Fact]) -> list[Step]:
    known = {f.ref: f.value for f in facts if f.status == "known"}
    return [
        Step(
            **step.model_dump(
                include={"action", "reason", "owner", "pays_for", "done_when", "assumptions"}
            ),
            after=sorted(set(step.after)),
            days=size(*DURATIONS[step.duration]),
            cost=_cost(step, known),
        )
        for step in planned
    ]


# Checks


class BadFormula(ValueError):
    pass


def evaluate(formula: str, values: dict[str, Amount]) -> Amount:
    """Calculates `F3 + F2 * TIME_LEFT` with units. Only the user's own numbers are allowed."""

    def value(node: ast.AST) -> Amount:
        match node:
            case ast.Constant():
                raise BadFormula(f"{node.value} is not a fact. Units are converted automatically")
            case ast.Name(id=name) if name in values:
                return values[name]
            case ast.Name(id=name):
                raise BadFormula(f"{name} is not a fact with a number")
            # Units are converted already. A factor such as 30 days per month is left out, and if it
            # was more than a conversion, the units of the two sides no longer match.
            case ast.BinOp(
                left=left, op=ast.Mult() | ast.Div(), right=ast.Constant(value=number)
            ) if number in CONVERSIONS:
                return value(left)
            case ast.BinOp(left=ast.Constant(value=number), op=ast.Mult(), right=right) if (
                number in CONVERSIONS
            ):
                return value(right)
            case ast.BinOp(left=left, op=ast.Mult(), right=right):
                return value(left).times(value(right))
            case ast.BinOp(left=left, op=ast.Div(), right=right):
                return value(left).times(value(right), -1)
            case ast.BinOp(left=left, op=ast.Add() | ast.Sub() as op, right=right):
                a, b = value(left), value(right)
                if a.dimensions != b.dimensions:
                    raise BadFormula("different units are added")
                return Amount(
                    a.value + b.value if isinstance(op, ast.Add) else a.value - b.value,
                    a.dimensions,
                )
        raise BadFormula("only + - * / and brackets are allowed")

    if len(formula) > 200:
        raise BadFormula("the formula is too long")
    try:
        result = value(ast.parse(formula.strip(), mode="eval").body)
    except SyntaxError as error:
        raise BadFormula("this is not a formula") from error
    except ZeroDivisionError as error:
        raise BadFormula("the formula divides by zero") from error
    if not math.isfinite(result.value):
        raise BadFormula("the result is not a number")
    return result


def numeric_values(facts: list[Fact], days_left: float | None) -> dict[str, Amount]:
    values = {
        f.ref: amount(float(f.value), f.unit)
        for f in facts
        if f.status == "known" and isinstance(f.value, int | float)
    }
    if days_left is not None and days_left > 0:
        values["TIME_LEFT"] = Amount(days_left, {"days": 1})
    return values


def total_in(formula: str, values: dict[str, Amount]) -> tuple[float, str]:
    """The result of a formula that gives a total in one unit, and that unit."""
    result = evaluate(formula, values)
    if list(result.dimensions.values()) != [1]:
        raise BadFormula("the result must be a total in one unit")
    unit = next(iter(result.dimensions))
    return result.value, unit.upper() if len(unit) == 3 else unit


def run_amount(proposed: ProposedAmount, values: dict[str, Amount]) -> CalculatedAmount:
    """A new number from the user's own ones, such as what is left after a sale."""
    if len(set(re.findall(r"[A-Z_]+\d*", proposed.formula)) & values.keys()) < 2:
        raise BadFormula("a calculation needs at least two different facts")
    value, unit = total_in(proposed.formula, values)
    return CalculatedAmount(name=proposed.name, value=value, unit=unit, formula=proposed.formula)


def run_check(check: ProposedCheck, values: dict[str, Amount]) -> Check:
    names = re.compile(r"[A-Z_]+\d*")
    needed_uses = set(names.findall(check.needed)) & values.keys()
    available_uses = set(names.findall(check.available)) & values.keys()
    if not needed_uses or not available_uses or needed_uses & available_uses:
        raise BadFormula("both sides need facts, and not the same ones")
    needed, available = evaluate(check.needed, values), evaluate(check.available, values)
    if needed.dimensions != available.dimensions:
        raise BadFormula("the two sides have different units, so they cannot be compared")
    if any(power < 0 for power in needed.dimensions.values()) or len(needed.dimensions) != 1:
        raise BadFormula("compare totals, not rates")
    unit = next(iter(needed.dimensions))
    return Check(
        name=check.name,
        needed=needed.value,
        available=available.value,
        needed_formula=check.needed,
        available_formula=check.available,
        unit=unit.upper() if len(unit) == 3 else unit,
        hard=False,  # decided by a separate review
        # A hair below is rounding, for example from the average length of a month.
        met=available.value >= needed.value * 0.98,
    )
