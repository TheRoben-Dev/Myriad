"""A tiny made-up model and some series, for comparing with the published code.

tests/data/chronos.json holds what chronos-forecasting 3.0.0 answers for these with the same weights, so the test
needs neither PyTorch nor a download.
"""

import numpy as np


def weights(shapes: dict[str, list[int]]) -> dict[str, np.ndarray]:
    random = np.random.default_rng(3)
    return {name: np.float32(random.normal(0, 0.3, shape)) for name, shape in shapes.items()}


def series() -> dict[str, tuple[np.ndarray, int]]:
    random = np.random.default_rng(1)
    months = np.arange(60)
    return {
        "trend": (np.arange(36) * 3 + 50 + random.normal(0, 5, 36), 6),
        "season": (100 + 30 * np.sin(months / 12 * 2 * np.pi) + random.normal(0, 4, 60), 12),
        "negative": (random.normal(-200, 500, 29), 5),
        "with zeros": (np.maximum(0, random.normal(0, 3, 50)), 7),
        "constant": (np.full(20, 7.0), 3),
        "long": (1000 + random.normal(0, 1, 1500).cumsum(), 40),
        "short": (np.array([3.0, 4.0, 5.0]), 2),
    }
