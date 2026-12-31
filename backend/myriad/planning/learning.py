"""What the user's own finished goals say about a new one. Nothing in this file asks a model, except for
which earlier goals are alike, which the pipeline does without telling the model how they went.

1. Time and cost: if goals of about the same size usually take longer than planned, new ranges are moved.
   The move is held back while there are few goals, and only used if it would have made the earlier plans
   better.
2. The share of similar goals that were reached, with a range.
3. Lessons: what surprised the user, and the risks that came true.
"""

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from statistics import fmean

from ..config.learning import (
    DAYS_MIN,
    FACTOR_MAX,
    FACTOR_MIN,
    GOALS_MIN,
    HELD_BACK,
    LESSONS_MAX,
    NOTICEABLE,
    RATE_Z,
    RATIO_MAX,
    SIZE_FACTOR,
)
from .schemas import Correction, Lesson, OwnRate, PastGoal, Range, Step
from .simulate import level
from .tracking import Finished, review


def _measured(goal: Finished, what: str) -> PastGoal | None:
    """What was planned before any correction, beside what it became. Otherwise a correction would later
    be read as the user's own accuracy, and be undone."""
    way, outcome = goal.way, goal.outcome
    if not outcome.counts or outcome.result not in ("reached", "partly"):
        return None
    if what == "days":
        planned, actual = way.plain_days or way.total_days, float(goal.days)
        if planned.typical < DAYS_MIN:
            return None
        actual = max(actual, 0.5)  # a date has no hours
    else:
        planned, actual = way.plain_cost or way.total_cost, outcome.cost
        # Prices that were known say nothing about how the user or Myriad estimates.
        if not actual or planned.typical <= 0 or planned.source != "estimate":
            return None
    return PastGoal(
        id=goal.track.project_id,
        goal=goal.plan.understanding.target,
        planned=planned.typical,
        actual=actual,
    )


def _shift(ratios: list[float]) -> float:
    """The usual ratio in logarithms, so that half and double weigh the same, pulled towards none."""
    return sum(ratios) / (len(ratios) + HELD_BACK)


def correction(what: str, goals: list[PastGoal], *planned: float) -> Correction | None:
    """`goals` in the order they ended, and what each way to reach the new goal is planned to take. A
    goal counts if it is about as large as at least one of the ways, since doing it yourself and hiring
    someone often differ many times over. None if there are none."""
    near = [
        g
        for g in goals
        if any(p / SIZE_FACTOR <= g.planned <= p * SIZE_FACTOR for p in planned if p > 0)
    ]
    if not near:
        return None
    limit = math.log(RATIO_MAX)
    ratios = [max(-limit, min(limit, math.log(g.actual / g.planned))) for g in near]
    factor = min(FACTOR_MAX, max(FACTOR_MIN, math.exp(_shift(ratios))))
    found = Correction(
        what=what, factor=factor, usual=math.exp(fmean(ratios)), goals=near, tested=0, closer=0,
        state="used",
    )  # fmt: skip
    if len(near) < GOALS_MIN:
        found.state = "too_few"
        return found
    # Each goal is guessed from only those that had ended before it, and compared with no correction.
    with_it = without = 0.0
    for n in range(2, len(ratios)):
        error = abs(ratios[n] - _shift(ratios[:n]))
        with_it, without = with_it + error, without + abs(ratios[n])
        found.tested += 1
        found.closer += error < abs(ratios[n])
    if with_it >= without:
        found.state = "no_better"
    elif abs(factor - 1) < NOTICEABLE:
        found.state = "as_planned"
    return found


def scaled(steps: list[Step], days: float, cost: float) -> list[Step]:
    """Only what was estimated is moved. A known price stays."""

    def times(span: Range, factor: float) -> Range:
        if span.source != "estimate" or factor == 1:
            return span
        return span.model_copy(
            update={name: getattr(span, name) * factor for name in ("low", "typical", "high")}
        )

    return [
        s.model_copy(update={"days": times(s.days, days), "cost": times(s.cost, cost)})
        for s in steps
    ]


def own_rate(goals: Iterable[Finished]) -> OwnRate | None:
    """How many of the similar goals were reached. The range is Wilson's, which holds for few goals."""
    goals = [g for g in goals if g.outcome.counts and g.outcome.result != "dropped"]
    if not goals:
        return None
    total = len(goals)
    reached = sum(g.outcome.result == "reached" for g in goals)
    share, z = reached / total, RATE_Z
    middle = (share + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(share * (1 - share) / total + z * z / (4 * total**2)) / (1 + z * z / total)
    return OwnRate(
        reached=reached,
        total=total,
        low=max(0.0, middle - half),
        high=min(1.0, middle + half),
        goals=[g.plan.understanding.target for g in goals],
        enough=total >= GOALS_MIN,
    )


def lessons(goals: Iterable[Finished]) -> list[Lesson]:
    """The newest first. What the user wrote comes before the risks that came true."""
    found = []
    for goal in reversed([g for g in goals if g.outcome.counts]):
        texts = [*goal.outcome.surprises]
        texts += [goal.way.risks[n - 1].description for n in goal.outcome.happened]
        found += [Lesson(goal=goal.plan.understanding.target, text=t) for t in dict.fromkeys(texts)]
    return found[:LESSONS_MAX]


@dataclass
class Past:
    """What a new plan may use, after what the user has switched off."""

    finished: list[Finished] = field(default_factory=list)
    similar: list[Finished] = field(default_factory=list)
    use: frozenset[str] = frozenset()

    def corrections(
        self, days: list[Range], costs: list[Range], currency: str | None
    ) -> list[Correction]:
        """One for time and one for cost, for all ways to reach the goal."""
        if "ranges" not in self.use:
            return []
        found = []
        # A quick way is not compared with anything, but does not stop the others.
        if longer := [d.typical for d in days if d.typical >= DAYS_MIN]:
            goals = [g for f in self.finished if (g := _measured(f, "days"))]
            found.append(correction("days", goals, *longer))
        # A way with only known prices is not moved, so it does not count.
        guessed = [c.typical for c in costs if c.source == "estimate" and c.typical > 0]
        if guessed:
            goals = [
                g
                for f in self.finished
                if f.plan.understanding.currency == currency and (g := _measured(f, "cost"))
            ]
            found.append(correction("cost", goals, *guessed))
        return [c for c in found if c]

    def rate(self) -> OwnRate | None:
        # A choice is not reached or missed in the same way.
        goals = [g for g in self.similar if not g.plan.understanding.options]
        return own_rate(goals) if "rates" in self.use else None

    def lessons(self) -> list[Lesson]:
        return lessons(self.similar) if "lessons" in self.use else []


def calibration(goals: list[Finished]) -> dict:
    """How good the predictions have been, counted over all finished goals."""
    goals = [g for g in goals if g.outcome.counts and g.outcome.result != "dropped"]
    counted = {what: {"total": 0, "inside": 0} for what in ("days", "cost")}
    risks = {name: {"total": 0, "happened": 0} for name in ("low", "medium", "high")}
    chances = {name: {"total": 0, "kept": 0} for name in ("low", "medium", "high")}
    for goal in goals:
        seen, way = review(goal), goal.way
        for what, count in counted.items():
            # Only ranges that were meant to hold 8 of 10 outcomes.
            if seen[what] and seen[what].predicted.coverage:
                count["total"] += 1
                count["inside"] += seen[what].inside
        for number, risk in enumerate(way.risks, 1):
            if risk.effect and risk.effect.chance.source != "estimate":
                continue  # that was not a level
            risks[risk.likelihood]["total"] += 1
            risks[risk.likelihood]["happened"] += number in goal.outcome.happened
        if way.chance:
            budget = goal.plan.budget
            kept = (
                goal.outcome.result == "reached"
                and seen["on_time"] is not False
                and (budget is None or goal.outcome.cost is None or goal.outcome.cost <= budget)
            )
            found = chances[level(way.chance.middle)]
            found["total"] += 1
            found["kept"] += kept
    return {"goals": len(goals), "needed": GOALS_MIN, **counted, "risks": risks, "chances": chances}
