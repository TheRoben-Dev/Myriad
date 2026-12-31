"""Ways to guess what comes next. Each takes a history without gaps, how many steps to guess, and after how
many steps the pattern starts again, and gives its middle guess for each step."""

import logging
from collections.abc import Callable

import numpy as np

Method = Callable[[np.ndarray, int, int], np.ndarray]


class TooShort(ValueError):
    """The history is too short for this method, but a longer one need not be."""


log = logging.getLogger("myriad.forecast")


# Simple ones. A model has to beat the best of these.


def last(history: np.ndarray, steps: int, season: int) -> np.ndarray:
    return np.full(steps, history[-1])


def average(history: np.ndarray, steps: int, season: int) -> np.ndarray:
    return np.full(steps, history.mean())


def trend(history: np.ndarray, steps: int, season: int) -> np.ndarray:
    """The same change for each step as on average so far."""
    change = (history[-1] - history[0]) / (len(history) - 1)
    return history[-1] + change * np.arange(1, steps + 1)


def season_before(history: np.ndarray, steps: int, season: int) -> np.ndarray:
    """What it was at the same time last year, or on the same day last week."""
    return history[len(history) - season + np.arange(steps) % season]


def simple(history_min: int, season: int) -> dict[str, Method]:
    found = {"last": last, "average": average, "trend": trend}
    if 1 < season <= history_min:
        found["season"] = season_before
    return found


# LightGBM: many small decision trees, fitted on this history alone.

LAGS = 6
ROWS_MIN = 30


def lightgbm(history: np.ndarray, steps: int, season: int) -> np.ndarray:
    """Learns the change from any day to one some steps later, from the changes before it."""
    import lightgbm as trees

    size = len(history)
    scale = float(np.abs(np.diff(history)).mean()) or 1.0
    seasonal = 1 < season <= size - steps

    def rows(start: np.ndarray, ahead: np.ndarray) -> np.ndarray:
        level = history[start]
        found = [(history[start - lag] - level) / scale for lag in range(1, LAGS + 1)]
        found += [ahead, (start + ahead) % season]
        if seasonal:
            # The same time one round earlier. Unknown at the start, which the trees can handle.
            place = start + ahead - season * np.ceil(ahead / season).astype(int)
            before = np.where(place >= 0, history[np.maximum(place, 0)] - level, np.nan)
            found.append(before / scale)
        return np.column_stack(found).astype(float)

    pairs = [(start, ahead) for ahead in range(1, steps + 1) for start in range(LAGS, size - ahead)]
    if len(pairs) < ROWS_MIN:
        raise TooShort
    start, ahead = np.array(pairs).T
    model = trees.train(
        {
            "objective": "regression", "learning_rate": 0.08, "num_leaves": 7, "min_data_in_leaf": 8,
            "seed": 1, "deterministic": True, "force_row_wise": True, "num_threads": 1, "verbose": -1,
        },
        trees.Dataset(rows(start, ahead), (history[start + ahead] - history[start]) / scale),
        num_boost_round=60,
    )  # fmt: skip
    coming = np.arange(1, steps + 1)
    return history[-1] + scale * model.predict(rows(np.full(steps, size - 1), coming))
