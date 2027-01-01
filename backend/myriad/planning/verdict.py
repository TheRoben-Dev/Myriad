"""Decides the verdict with fixed rules. The model's opinion is one input, never the decision.

Rules are tried in order and the first that applies wins:

1. impossible: the deadline has passed, or a hard limit is broken by the user's own numbers.
   The model's judgement alone can never lead here.
2. unrealistic: time or cost does not fit even with every step at its lowest, or not when most goes
   well and the model is doubtful too, or the model judges the goal very unlikely. Always shown as an
   estimate.
3. undetermined: the model cannot tell, or too many important questions are unanswered,
   or the user has amounts in two currencies and there is no exchange rate.
4. with_changes: a softer limit is broken, a middle estimate does not fit, the model says that
   something must change, a published rate that fits well says that few succeed, the user has reached
   few of their own similar goals, or the risks that
   would stop the plan are likely even when read kindly.
5. feasible.

Time and cost come from the simulation of the recommended plan: `low` is what nine of ten runs exceed.
"""

import math
import re
from dataclasses import dataclass
from datetime import date

from ..config.estimates import LEVELS, UNKNOWN_LIMIT
from .calculate import time_left
from .compare import LOSS
from .rates import applied
from .schemas import (
    Assessment,
    BaseRate,
    Chance,
    Check,
    Fact,
    Forecast,
    OwnRate,
    Range,
    Reason,
    Understanding,
    Verdict,
    Weighing,
)

_ENOUGH = re.compile(
    r"\b(?:enough|sufficient|covers?|tillräcklig\w*|räcker|täcker)\b", re.IGNORECASE
)
_NOT = re.compile(r"\b(?:not|never|no|barely|hardly|inte|aldrig|knappt|ej)\b|n't\b", re.IGNORECASE)
_ABOUT = {
    "cost": re.compile(
        r"\b(?:money|budget|savings|saved|funds|cost|pengar|budget\w*|spar\w*|kostnad\w*)\b",
        re.IGNORECASE,
    ),
    "time": re.compile(
        r"\b(?:time|days|weeks|months|tid|tiden|dagar\w*|veckor\w*|månader\w*)\b", re.IGNORECASE
    ),
}


def _denies(text: str, missed: list[Reason]) -> bool:
    """Whether an opinion says that there is enough of what the plan runs out of."""
    if not _ENOUGH.search(text) or _NOT.search(text):
        return False
    return any(_ABOUT[reason.code.partition("_")[0]].search(text) for reason in missed)


_SHORT = re.compile(
    r"\b(?:insufficient|(?:not|n't|never)(?: \w+){0,2} (?:enough|sufficient|reach|cover)|"
    r"too (?:low|little|small|slow|far)|(?:falls?|fell|falling) short|otillräcklig\w*|"
    r"(?:inte|aldrig)(?: \w+){0,2} (?:räck\w*|tillräcklig\w*|nå|når|nås|uppnås|täcker?)|"
    r"(?:räcker|når|nås|täcker)(?: \w+){0,2} (?:inte|aldrig)|för (?:låg\w*|lit\w*|långsam\w*|små))\b"
    r"|n't (?:enough|reach|cover)\b",
    re.IGNORECASE,
)
_SUPPOSED = re.compile(r"\b(?:if|unless|om|ifall|såvida)\b", re.IGNORECASE)
_SAVING = re.compile(
    r"\b(?:savings?|saved|surplus|money|balance|rate|pace|target|goal|amount|spar\w*|besparing\w*|"
    r"överskott\w*|pengar\w*|saldo\w*|takt\w*|mål\w*|belopp\w*)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Enough:
    """The goal's own number is reached in time, by the user's numbers or if nothing changes."""

    text: str  # to the model
    reason: str  # to the user


def reached(checks: list[Check], forecasts: list[Forecast], language: str) -> Enough | None:
    """Only for what adds up until the deadline. That a price fits in a budget does not reach a goal."""
    if any(not c.met for c in checks):
        return None
    for c in checks:
        if "TIME_LEFT" in c.available_formula and len(c.unit) == 3 and c.unit.isupper():
            needed, available = round(c.needed), round(c.available)
            text = f"The calculation gives {available} {c.unit} by the deadline, and {needed} is needed"
            reason = {
                "en": f"Your numbers give {available} {c.unit} by the deadline, and {needed} is needed.",
                "sv": f"Dina siffror ger {available} {c.unit} till slutdatumet, och {needed} behövs.",
            }
            return Enough(text, reason[language])
    for f in forecasts:
        known = f.aim is not None and f.whole_way and f.has_deadline
        if known and f.chance and f.chance.low >= LEVELS[1]:
            reason = {
                "en": "You most likely reach the target in time if nothing changes.",
                "sv": "Du når troligen målet i tid om inget ändras.",
            }
            return Enough(
                "The user's own table shows that the target is most likely reached in time if "
                "nothing changes",
                reason[language],
            )
    return None


def denied(text: str, enough: Enough) -> bool:
    """Whether an opinion says that the number is not reached, although it is."""
    return (
        text != enough.reason
        and bool(_SHORT.search(text) and _SAVING.search(text))
        and not _SUPPOSED.search(text)
    )


def _broken(check: Check) -> Reason:
    values = {
        "name": check.name,
        "needed": check.needed,
        "available": check.available,
        "unit": check.unit,
    }
    return Reason(code="check_broken", values=values)


def _about(value: float, above: float = 0) -> int:
    """Two digits, because an estimate is not known to the krona. Stays above the limit it broke."""
    step = 10 ** max(0, math.floor(math.log10(value)) - 1) if value >= 1 else 1
    rounded = round(value / step) * step
    return rounded if rounded > above else math.ceil(value)


def blocker(understanding: Understanding, checks: list[Check], today: date) -> Verdict | None:
    """What makes the goal impossible as stated, before any plan is made."""
    reasons, change = [], None
    if understanding.deadline and understanding.deadline < today:
        reasons.append(
            Reason(code="deadline_passed", values={"date": understanding.deadline.isoformat()})
        )
        change = Reason(code="later_deadline")
    for check in checks:
        if check.hard and not check.met:
            reasons.append(_broken(check))
            change = change or Reason(code="close_gap", values=_broken(check).values)
    if not reasons:
        return None
    return Verdict(code="impossible", source="calculated", reasons=reasons[:3], change=change)


def budget_of(facts: list[Fact]) -> float | None:
    amounts = [
        f.value
        for f in facts
        if f.role == "spending_limit"
        and f.status == "known"
        and isinstance(f.value, int | float)
        and not LOSS.search(f.label)  # the most to lose in value is no budget to spend
    ]
    # Two different budgets are contradictory. The lower one is the safe reading.
    return min(amounts) if amounts else None


def recommend(weighing: Weighing, options: list[str]) -> Verdict:
    """For a choice there is nothing to reach, so the result is an option instead of a chance."""
    chosen = weighing.choice in options
    return Verdict(
        code="recommended" if chosen else "undetermined",
        choice=weighing.choice if chosen else None,
        source="estimate",
        reasons=[Reason(code="model", text=text) for text in weighing.reasons],
        change=Reason(code="model", text=weighing.would_change) if chosen else None,
        missing=[] if chosen else weighing.missing,
    )


def decide(
    understanding: Understanding,
    facts: list[Fact],
    checks: list[Check],
    days: Range,
    cost: Range,
    assessment: Assessment,
    today: date,
    no_rate: list[str] | None = None,
    chance: Chance | None = None,
    rates: list[BaseRate] | None = None,
    least: tuple[float, float] | None = None,
    own: OwnRate | None = None,
) -> Verdict:
    """`no_rate` names the exchange rates that are missing between the user's own amounts. `rates` are
    published ones for goals like this. `least` is the days and the cost if every step is at its lowest.
    `own` is how many similar goals the user has reached."""
    if found := blocker(understanding, checks, today):
        return found

    left = time_left(understanding.deadline, today)
    budget = budget_of(facts)
    opinions = [Reason(code="judgement", text=text) for text in assessment.reasons]
    suggested = (
        Reason(code="nothing")
        if assessment.change.kind == "nothing"
        else Reason(code="judgement", text=assessment.change.text)
        if assessment.change.text.strip()
        else None
    )

    def misses(part: str) -> tuple[list[Reason], Reason | None]:
        reasons, change = [], None
        if left is not None and (needed := getattr(days, part)) > left:
            values = {"needed": _about(needed, left), "available": left}
            code = f"time_{part}"
            if understanding.deadline == today:
                code, values = f"{code}_today", {"needed": values["needed"]}
            reasons.append(Reason(code=code, values=values))
            # Always up to the middle outcome. What only the luckiest outcomes need is bad advice.
            change = Reason(code="more_days", values={"days": _about(max(1, days.typical - left))})
        if budget is not None and (needed := getattr(cost, part)) > budget:
            values = {"needed": _about(needed, budget), "available": budget}
            reasons.append(Reason(code=f"cost_{part}", values=values))
            more = {"amount": _about(cost.typical - budget)}
            change = change or Reason(code="more_money", values=more)
        return reasons, change

    def verdict(code: str, reasons: list[Reason], change: Reason | None = None, **more) -> Verdict:
        first = reasons[0].code if reasons else ""
        source = {
            "check_broken": "calculated",
            "few_succeed": "base_rate",
            "few_reached": "data",
        }.get(first, "estimate")
        return Verdict(code=code, source=source, reasons=reasons[:3], change=change, **more)

    # What was calculated from the user's own numbers always comes before opinions.
    soft = [_broken(c) for c in checks if not c.met]
    soft_change = Reason(code="close_gap", values=soft[0].values) if soft else None

    reasons, change = misses("low")
    # The size of a cost is a rough guess: a course for 15 000 lands in 10 000 to 100 000, where nine
    # of ten outcomes are above the budget. Alone, that is no reason to call the goal unrealistic.
    never_fits = least is None or (
        (left is not None and least[0] > left) or (budget is not None and least[1] > budget)
    )
    doubted = assessment.outlook in ("if_changed", "almost_none")
    if reasons and (never_fits or doubted):
        return verdict("unrealistic", soft + reasons + opinions, soft_change or change)
    if assessment.outlook == "almost_none":
        return verdict("unrealistic", soft + opinions, soft_change or suggested)

    unknown = [f.label for f in facts if f.status == "unknown" and f.impact == "high"]
    if assessment.outlook == "cannot_tell" or len(unknown) >= UNKNOWN_LIMIT:
        missing = list(dict.fromkeys(unknown + assessment.missing))
        return verdict("undetermined", opinions, suggested, missing=missing)

    if no_rate and not soft:
        # Whether the money is enough is not known, whatever the model says.
        wanted = None if suggested and suggested.code == "nothing" else suggested
        return verdict("undetermined", opinions, wanted, missing=no_rate + assessment.missing)

    reasons, change = misses("typical")
    if soft or reasons:
        # "You have enough money" beside "the plan usually costs more" would confuse.
        opinions = [r for r in opinions if not _denies(r.text, reasons)]
        return verdict("with_changes", soft + reasons + opinions, soft_change or change)
    if assessment.outlook == "if_changed":
        return verdict("with_changes", opinions, suggested)
    few = next((r for r in rates or [] if r.fit == "close" and applied(r)[1] < LEVELS[0]), None)
    if few:
        # Few of those like the user succeed, so the goal is not simply feasible.
        low, high = (1 - few.high, 1 - few.low) if few.opposite else (few.low, few.high)
        values = {"what": few.what, "low": low, "high": high}
        reasons = [Reason(code="few_succeed", values=values)]
        return verdict("with_changes", reasons + opinions, suggested)
    if own and own.enough and own.high < LEVELS[0]:
        # The same, counted on the user's own goals.
        reasons = [Reason(code="few_reached", values={"reached": own.reached, "total": own.total})]
        return verdict("with_changes", reasons + opinions, suggested)
    if chance and chance.level_high == "low":
        # Time and budget fit on their own, so it is the risks that would stop the plan.
        reasons = [Reason(code="risks_stop")]
        return verdict("with_changes", reasons + opinions, Reason(code="lower_risks"))
    return verdict("feasible", opinions)
