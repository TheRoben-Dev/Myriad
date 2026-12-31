"""Chooses a method by how well it would have done before, and measures how sure it is.

Every test stands at an earlier day, sees only what was known then, and guesses what came after. The errors
of the best method are then the width of its range. No model says itself how sure it is.
"""

import logging
import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy.special import stdtr, stdtrit

from ..config.forecast import (
    BETTER_BY,
    HISTORY_MIN,
    RANGE_SHARE,
    RANGE_SHARE_MIN,
    RANGE_TESTS_MIN,
    TESTS_FOR_CHANCE,
    TESTS_FOR_RANGE,
    TESTS_MAX,
)
from .methods import Method, TooShort, simple

log = logging.getLogger("myriad.forecast")


@dataclass(frozen=True)
class Result:
    method: str
    fitted: bool  # a model that beat the simple methods
    # chance: a range and a percentage. range: too few tests for a percentage. unreliable: its earlier
    # ranges were too narrow, so there is none now.
    state: Literal["chance", "range", "unreliable"]
    middle: np.ndarray  # for each step, or the sum up to it
    low: np.ndarray
    high: np.ndarray
    tests: int
    side_by_side: float  # how many tests there would be without overlap
    inside: int  # earlier ranges that held the outcome, of `ranged`
    ranged: int
    error: float  # how far off it usually was at the last step
    simple_method: str
    simple_error: float
    tried: list[str]  # the models that were tested
    spread: float  # of the last step

    def chance(self, wanted: float, at_least: bool) -> tuple[float, float, float] | None:
        """How likely the last value is to reach `wanted`, with the ends of a range for that."""
        if self.state != "chance":
            return None
        if self.spread == 0:
            return None  # it has never moved, which says nothing about how likely it is to
        share = float(stdtr(self.side_by_side, (self.middle[-1] - wanted) / self.spread))
        share = share if at_least else 1 - share
        low, high = wilson(share, self.side_by_side)
        return low, share, high


def wilson(share: float, total: float, z: float = 1.2816) -> tuple[float, float]:
    """Where the true share is 8 times of 10, when `share` was seen in `total` tries."""
    middle = (share + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(share * (1 - share) / total + z * z / (4 * total**2)) / (1 + z * z / total)
    return max(0.0, middle - half), min(1.0, middle + half)


def first_test(size: int, steps: int, season: int) -> int:
    """How much is known at the first test: a third of the history and a whole round of the pattern, if
    enough is left after it. Tests on much less would say little about a forecast made from all of it."""
    start = max(HISTORY_MIN, season, size // 3)
    return start if size - start >= TESTS_FOR_CHANCE * steps else HISTORY_MIN


def steps_possible(size: int) -> int:
    """How far ahead can be tested at least twice, side by side."""
    return max(0, (size - HISTORY_MIN) // TESTS_FOR_RANGE)


def _width(errors: np.ndarray, tests: float) -> np.ndarray:
    """From the middle to the end of the range. Few tests give a wider one (Student's t). The errors are
    not evened out first, so a method that is always off in one direction gets a wider range for it."""
    return stdtrit(tests, 0.5 + RANGE_SHARE / 2) * np.sqrt(np.mean(errors**2, axis=0))


def backtest(
    history: np.ndarray, steps: int, season: int, fitted: dict[str, Method], *,
    total: bool = False, skip: int = 0,
) -> Result | None:  # fmt: skip
    """None if there is too little to test on. With `total`, it is about the sum of the steps, without the
    first `skip` of them, which have passed already although nothing is known about them."""
    history = np.asarray(history, dtype=float)
    size = len(history)
    if steps < 1 or steps > steps_possible(size):
        return None
    start = first_test(size, steps, season)
    days = np.arange(start, size - steps + 1)
    side_by_side = 1 + (len(days) - 1) / steps
    if len(days) > TESTS_MAX:
        days = days[np.linspace(0, len(days) - 1, TESTS_MAX).round().astype(int)]

    def made(method: Method, known: np.ndarray) -> np.ndarray:
        found = np.asarray(method(known, steps, season), dtype=float)
        if found.shape != (steps,) or not np.isfinite(found).all():
            raise ValueError("not a forecast")
        return counted(found)

    def counted(values: np.ndarray) -> np.ndarray:
        return np.cumsum(np.where(np.arange(steps) < skip, 0, values)) if total else values

    happened = np.array([counted(history[day : day + steps]) for day in days])

    def errors(method: Method) -> np.ndarray:
        return np.array([made(method, history[:day]) for day in days]) - happened

    methods: dict[str, Method] = simple(start, season)
    off = {name: errors(method) for name, method in methods.items()}
    best = min(off, key=lambda name: np.abs(off[name]).mean())
    chosen, tried = best, []
    for name, method in fitted.items():
        found = off[best].copy()  # stands in for it where the history is too short for it
        could = np.zeros(len(days), dtype=bool)
        try:
            for n, day in enumerate(days):
                try:
                    found[n], could[n] = made(method, history[:day]) - happened[n], True
                except TooShort:
                    continue
            made(method, history)
        except Exception as error:  # noqa: BLE001 - a model that fails is left out, not the forecast
            log.info("%s could not forecast: %s", name, type(error).__name__)
            continue
        if not could.any() or 1 + np.ptp(days[could]) / steps < TESTS_FOR_RANGE:
            continue  # too few tests to compare it on
        tried.append(name)
        mine, simply = (np.abs(x[could]).mean(axis=1) for x in (found, off[best]))
        beats = mine.mean() < (1 - BETTER_BY) * simply.mean() and (mine < simply).mean() > 0.5
        if beats and (chosen == best or np.abs(found).mean() < np.abs(off[chosen]).mean()):
            off[name], methods[name], chosen = found, method, name

    # Would the ranges have held? Each is made from tests that had ended by then.
    inside = ranged = 0
    for n, day in enumerate(days):
        ended = off[chosen][days + steps <= day]
        if len(ended) < 2:
            continue
        apart = 1 + (days[len(ended) - 1] - days[0]) / steps
        ranged += 1
        # An error of nothing at all in a range of nothing at all counts as inside.
        inside += abs(off[chosen][n, -1]) <= _width(ended[:, -1], apart) + 1e-9

    middle = made(methods[chosen], history)
    width = _width(off[chosen], side_by_side)
    if ranged and inside / ranged < RANGE_SHARE_MIN:
        state = "unreliable"
    elif ranged < RANGE_TESTS_MIN or side_by_side < TESTS_FOR_CHANCE:
        state = "range"
    else:
        state = "chance"
    return Result(
        method=chosen, fitted=chosen != best, state=state, middle=middle, low=middle - width,
        high=middle + width, tests=len(days), side_by_side=side_by_side, inside=int(inside), ranged=ranged,
        error=float(np.abs(off[chosen][:, -1]).mean()), simple_method=best,
        simple_error=float(np.abs(off[best][:, -1]).mean()), tried=tried,
        spread=float(np.sqrt(np.mean(off[chosen][:, -1] ** 2))),
    )  # fmt: skip
