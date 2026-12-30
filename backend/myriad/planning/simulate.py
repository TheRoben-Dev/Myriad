"""Plays a plan thousands of times with different luck. Nothing in this file asks a model.

Each run draws a time and a cost for every step and decides which risks happen. What the user knows
exactly stays the same in every run.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from ..config.estimates import (
    CAUSES_TOGETHER,
    LEVELS,
    RUNS,
    SEED,
    SPREAD,
    STEPS_TOGETHER,
)
from .schemas import Chance, Driver, Level, PlanRisk, Range, Source, Step

WEAKEST: list[Source] = ["calculated", "data", "base_rate", "estimate"]
DRIVERS_SHOWN = 3


def weakest(sources: list[Source]) -> Source:
    return max(sources, key=WEAKEST.index, default="calculated")


def level(share: float) -> Level:
    return "low" if share < LEVELS[0] else "high" if share > LEVELS[1] else "medium"


def _even(normal: np.ndarray) -> np.ndarray:
    """Spreads draws evenly between 0 and 1 and keeps their order, so also what they have in common."""
    places = np.empty(len(normal))
    places[np.argsort(normal)] = np.arange(len(normal))
    return (places + 0.5) / len(normal)


def _within(span: Range, luck: np.ndarray | float) -> np.ndarray:
    """A value in the range for luck from 0 to 1. The middle is most common. Wide ranges are walked by
    ratio: from 10 to 1000, half of the values are below 100."""
    luck = np.asarray(luck, dtype=float)
    if span.low >= span.high:
        return np.full(luck.shape, span.low)
    place = np.where(luck < 0.5, np.sqrt(luck / 2), 1 - np.sqrt((1 - luck) / 2))
    if span.low <= 0:
        return span.low + (span.high - span.low) * place
    return span.low * (span.high / span.low) ** place


@dataclass(frozen=True)
class Outcome:
    total_days: Range
    total_cost: Range
    chance: Chance | None
    drivers: list[Driver]


# What is uncertain: ("step_days", 0) is the time of the first step, and so on.
Input = tuple[str, int]


class _Runs:
    def __init__(self, steps: list[Step], risks: list[PlanRisk], seed: int, deadline: bool):
        self.steps, self.deadline = steps, deadline
        self.risks = [(n, r, r.effect) for n, r in enumerate(risks) if r.effect]
        draw = np.random.default_rng(seed)

        def together(common: np.ndarray, share: float) -> np.ndarray:
            own = draw.standard_normal(RUNS)
            return _even(math.sqrt(share) * common + math.sqrt(1 - share) * own)

        hope = draw.standard_normal(RUNS)
        self.luck: dict[Input, np.ndarray] = {}
        for n in range(len(steps)):
            self.luck["step_days", n] = together(hope, STEPS_TOGETHER)
            self.luck["step_cost", n] = together(hope, STEPS_TOGETHER)
        causes: dict[int, np.ndarray] = {}
        first: dict[int, int] = {}  # the first risk with the same cause
        for n, _, effect in self.risks:
            earlier = effect.same_cause_as
            first[n] = first.get(earlier - 1, n) if earlier else n
            if first[n] not in causes:
                causes[first[n]] = draw.standard_normal(RUNS)
            self.luck["risk", n] = together(causes[first[n]], CAUSES_TOGETHER)
            # How bad it is has nothing to do with whether it happens.
            self.luck["size", n] = _even(draw.standard_normal(RUNS))

    def play(
        self, fixed: dict[Input, float] | None = None, likely: float = 0.5
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Days, cost and whether something stopped the plan, for every run. `fixed` holds luck
        that is the same in all runs, and for a risk 1 if it happens and 0 if not. `likely` is where
        in their range the likelihoods are."""
        fixed = fixed or {}

        def value(name: Input, span: Range) -> np.ndarray:
            return _within(span, np.full(RUNS, fixed[name]) if name in fixed else self.luck[name])

        late = [np.zeros(RUNS) for _ in range(len(self.steps) + 1)]
        cost, stopped = np.zeros(RUNS), np.zeros(RUNS, dtype=bool)
        for n, risk, effect in self.risks:
            if ("risk", n) in fixed:
                happens = np.full(RUNS, fixed["risk", n] > 0.5)
            else:
                chance = effect.chance.low + (effect.chance.high - effect.chance.low) * likely
                happens = self.luck["risk", n] < chance
            if effect.stops or (effect.misses_deadline and self.deadline):
                stopped |= happens
            if effect.days:
                # Without a step, the whole plan is late.
                late[risk.step or 0] += happens * _within(effect.days, self.luck["size", n])
            if effect.cost:
                cost += happens * _within(effect.cost, self.luck["size", n])
        ends: list[np.ndarray] = []
        for n, step in enumerate(self.steps):  # a step only waits for earlier ones
            start = np.zeros(RUNS)
            for earlier in step.after:
                start = np.maximum(start, ends[earlier - 1])
            ends.append(start + value(("step_days", n), step.days) + late[n + 1])
            cost += value(("step_cost", n), step.cost)
        days = np.maximum.reduce(ends) if ends else np.zeros(RUNS)
        return days + late[0], cost, stopped

    def uncertain(self) -> dict[Input, Source]:
        found: dict[Input, Source] = {}
        for n, step in enumerate(self.steps):
            for kind, span in (("step_days", step.days), ("step_cost", step.cost)):
                if span.high > span.low:
                    found[kind, n] = span.source
        for n, _, effect in self.risks:
            late = effect.misses_deadline and self.deadline
            if effect.stops or late or effect.days or effect.cost:
                found["risk", n] = effect.chance.source
        return found


def shortest(steps: list[Step]) -> tuple[float, float]:
    """Days and cost if every step is as fast and as cheap as its size allows."""
    ends: list[float] = []
    for step in steps:
        ends.append(max((ends[n - 1] for n in step.after), default=0) + step.days.low)
    return max(ends, default=0), sum(step.cost.low for step in steps)


def _span(values: np.ndarray, source: Source) -> Range:
    low, typical, high = (float(v) for v in np.percentile(values, (SPREAD[0], 50, SPREAD[1])))
    coverage = (SPREAD[1] - SPREAD[0]) / 100 if source != "calculated" else None
    return Range(low=low, typical=typical, high=high, source=source, coverage=coverage)


def simulate(
    steps: list[Step],
    risks: list[PlanRisk],
    days_left: float | None,
    budget: float | None,
    seed: int = SEED,
) -> Outcome:
    runs = _Runs(steps, risks, seed, days_left is not None)
    uncertain = runs.uncertain()
    limits = [
        name
        for name, counts in (
            ("time", days_left is not None),
            ("budget", budget is not None),
            ("stops", any(effect.stops for _, _, effect in runs.risks)),
        )
        if counts
    ]

    def kept(days, cost, stopped) -> float:
        fine = ~stopped
        if days_left is not None:
            fine &= days <= days_left
        if budget is not None:
            fine &= cost <= budget
        return float(fine.mean())

    days, cost, _ = runs.play()
    # The size of a delay is always an estimate, also when its likelihood is published.
    on_days = [source for (kind, _), source in uncertain.items() if kind == "step_days"]
    on_days += ["estimate" for _, _, effect in runs.risks if effect.days]
    on_cost = [source for (kind, _), source in uncertain.items() if kind == "step_cost"]
    on_cost += ["estimate" for _, _, effect in runs.risks if effect.cost]
    total_days, total_cost = _span(days, weakest(on_days)), _span(cost, weakest(on_cost))

    chance = None
    if limits:
        low, middle, high = (kept(*runs.play(likely=place)) for place in (1.0, 0.5, 0.0))
        chance = Chance(
            low=low,
            middle=middle,
            high=high,
            level_low=level(low),
            level_high=level(high),
            source=_chance_source(runs, uncertain, limits),
            counts=limits,
        )
    drivers = _drivers(runs, uncertain, total_days, total_cost, kept if limits else None)
    return Outcome(total_days, total_cost, chance, drivers)


def _chance_source(runs: _Runs, uncertain: dict[Input, Source], limits: list[str]) -> Source:
    """The weakest source among all that can touch a limit. Also when a guess changes nothing: that the
    time is plenty rests on the guess as well."""
    found: list[Source] = []
    if "time" in limits:
        found += [source for (kind, _), source in uncertain.items() if kind == "step_days"]
    if "budget" in limits:
        found += [source for (kind, _), source in uncertain.items() if kind == "step_cost"]
    for _, _, effect in runs.risks:
        if effect.stops or (effect.misses_deadline and "time" in limits):
            found.append(effect.chance.source)
        if (effect.days and "time" in limits) or (effect.cost and "budget" in limits):
            # The size of a delay is a guess, also when its likelihood is published.
            found.append("estimate")
    return weakest(found)


def _drivers(
    runs: _Runs,
    uncertain: dict[Input, Source],
    total_days: Range,
    total_cost: Range,
    kept: Callable[..., float] | None,
) -> list[Driver]:
    """What the user should find out first: changes one thing at a time and looks at the total."""
    found: list[tuple[float, Driver]] = []
    for name in uncertain:
        kind, n = name
        ends = (0.0, 1.0) if kind == "risk" else (SPREAD[0] / 100, SPREAD[1] / 100)
        good, bad = (runs.play({name: luck}) for luck in ends)
        moved = []
        for moves, part, total in (("days", 0, total_days), ("cost", 1, total_cost)):
            low, high = (float(np.median(result[part])) for result in (good, bad))
            if high > low and total.typical > 0:
                moved.append(((high - low) / total.typical, moves, low, high))
        # What moves the total by less than a tenth is not worth the user's time.
        moved = [m for m in moved if m[0] >= 0.1]
        weight = kept(*good) - kept(*bad) if kept else 0.0
        effect = runs.risks and next((e for i, _, e in runs.risks if i == n), None)
        if kind == "risk" and effect and effect.stops:
            moved = [(1.0, "stops", 0.0, 1.0)]
        elif kind == "risk" and effect and effect.misses_deadline and runs.deadline:
            moved = [(1.0, "late", 0.0, 1.0)]
        if not moved:
            continue
        change, moves, low, high = max(moved)
        # The chance to keep the limits counts most. Without limits, the size of the change does.
        driver = Driver(kind=kind, number=n + 1, moves=moves, low=low, high=high)
        found.append((10 * weight + min(change, 5.0), driver))
    found.sort(key=lambda pair: -pair[0])
    return [driver for _, driver in found[:DRIVERS_SHOWN]]
