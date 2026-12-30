"""Decides the verdict with fixed rules. The model's opinion is one input, never the decision.

Rules are tried in order and the first that applies wins:

1. impossible: the deadline has passed, or a hard limit is broken by the user's own numbers.
   The model's judgement alone can never lead here.
2. unrealistic: even the lowest estimate of time or cost does not fit, or the model judges the goal
   very unlikely. Always shown as an estimate.
3. undetermined: the model cannot tell, or too many important questions are unanswered,
   or the user has amounts in two currencies and there is no exchange rate.
4. with_changes: a softer limit is broken, a middle estimate does not fit, or the model says that
   something must change.
5. feasible.
"""

from datetime import date

from ..config.estimates import UNKNOWN_LIMIT
from .compare import LOSS
from .schemas import Assessment, Check, Fact, Range, Reason, Understanding, Verdict, Weighing


def _broken(check: Check) -> Reason:
    values = {
        "name": check.name,
        "needed": check.needed,
        "available": check.available,
        "unit": check.unit,
    }
    return Reason(code="check_broken", values=values)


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
) -> Verdict:
    """`no_rate` names the exchange rates that are missing between the user's own amounts."""
    if found := blocker(understanding, checks, today):
        return found

    left = (understanding.deadline - today).days if understanding.deadline else None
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
            values = {"needed": round(needed), "available": left}
            reasons.append(Reason(code=f"time_{part}", values=values))
            change = Reason(code="more_days", values={"days": round(needed - left)})
        if budget is not None and (needed := getattr(cost, part)) > budget:
            values = {"needed": round(needed), "available": budget}
            reasons.append(Reason(code=f"cost_{part}", values=values))
            change = change or Reason(code="more_money", values={"amount": round(needed - budget)})
        return reasons, change

    def verdict(code: str, reasons: list[Reason], change: Reason | None = None, **more) -> Verdict:
        source = "calculated" if reasons and reasons[0].code == "check_broken" else "estimate"
        return Verdict(code=code, source=source, reasons=reasons[:3], change=change, **more)

    # What was calculated from the user's own numbers always comes before opinions.
    soft = [_broken(c) for c in checks if not c.met]
    soft_change = Reason(code="close_gap", values=soft[0].values) if soft else None

    reasons, change = misses("low")
    if reasons:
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
        return verdict("with_changes", soft + reasons + opinions, soft_change or change)
    if assessment.outlook == "if_changed":
        return verdict("with_changes", opinions, suggested)
    return verdict("feasible", opinions)
