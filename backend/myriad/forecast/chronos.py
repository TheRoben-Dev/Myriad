"""Chronos-3 in plain NumPy, for one series at a time and only its middle forecast.

The published package needs PyTorch, which is several times larger than all of Myriad. The part of the model that
is needed here is small: no text, no related series, and no quantiles, because how sure a forecast is gets
measured on the user's own past instead.

Follows the reference code in chronos-forecasting 3.0.0, Copyright Amazon.com, Inc. or its affiliates, licensed
under Apache-2.0: https://github.com/amazon-science/chronos-forecasting. The results are compared with it in
tests/test_chronos.py.
"""

import json
import math
import struct
from pathlib import Path

import numpy as np

PATCH = 16
HEAD_SIZE = 64
STEPS_MAX = 1024  # that the model writes at once
CONTEXT_MAX = 32768
TIME_SCALE = 8192
ROPE_BASE = 10000.0
COUNT_REFERENCE = 129.0
EPSILON = 1e-6
# A short history is read with every value repeated, and the forecast averaged back.
REPEAT, REPEAT_UP_TO = 4, 1024

# Parts for text, related series and sums, which are not used here.
_UNUSED = ("aggregation_head.", "text.projector.", "text.tags.")


def read_weights(path: Path) -> dict[str, np.ndarray]:
    """The tensors in a safetensors file, https://github.com/huggingface/safetensors#format"""
    kinds = {"F16": np.float16, "F32": np.float32}
    with path.open("rb") as file:
        (size,) = struct.unpack("<Q", file.read(8))
        if size > 10_000_000:
            raise ValueError("not a safetensors file")
        about = json.loads(file.read(size))
        found = {}
        for name, item in about.items():
            if name == "__metadata__" or name.startswith(_UNUSED):
                continue
            start, end = item["data_offsets"]
            file.seek(8 + size + start)
            values = np.frombuffer(file.read(end - start), dtype=kinds[item["dtype"]])
            found[name] = values.reshape(item["shape"]).astype(np.float32)
    return found


def _silu(x: np.ndarray) -> np.ndarray:
    return x / (1 + np.exp(-np.clip(x, -80, 80)))


def _spreads(context: np.ndarray, scale: float) -> list[float]:
    """How much the newest whole, half, quarter and eighth of the history vary, compared with its scale."""
    found = []
    for part in (1.0, 0.5, 0.25, 0.125):
        window = context[len(context) - math.floor(len(context) * part) :]
        varies = len(window) >= 2
        if part < 1:
            found.append(float(window.std()) if varies else 0.0)
        found.append(float(np.subtract(*np.percentile(window, (75, 25)))) if varies else 0.0)
    return [math.log(max(value / scale, 1e-3)) for value in found]


class Chronos:
    def __init__(self, weights: dict[str, np.ndarray]):
        self._w = weights
        self._width = weights["shared.weight"].shape[1]
        self._layers = 1 + max(
            int(name.split(".")[2]) for name in weights if name.startswith("encoder.block.")
        )
        self._levels = weights["output_patch_embedding.output_layer.bias"].size // PATCH
        speeds = 1 / ROPE_BASE ** (np.arange(0, HEAD_SIZE, 2, dtype=np.float32) / HEAD_SIZE)
        speeds[1::2] = 0  # the other half is for related series
        self._speeds = speeds

    @classmethod
    def load(cls, path: Path) -> "Chronos":
        return cls(read_weights(path))

    def forecast(self, history: np.ndarray, steps: int) -> np.ndarray:
        """The middle forecast for the next `steps` values. `history` has no gaps."""
        history = np.asarray(history, dtype=np.float32)
        if not 1 <= steps <= STEPS_MAX or not len(history) or not np.isfinite(history).all():
            raise ValueError("cannot be forecast")
        found = self._repeated(history, steps)
        if history.min() != 0:
            # The model does not treat up and down quite alike, so both are averaged.
            found = (found - self._repeated(-history, steps)) / 2
        return np.maximum(found, 0) if history.min() >= 0 else found

    def _repeated(self, history: np.ndarray, steps: int) -> np.ndarray:
        if len(history) > REPEAT_UP_TO or REPEAT * steps > STEPS_MAX:
            return self._run(history[-CONTEXT_MAX:], steps)
        found = self._run(np.repeat(history, REPEAT), REPEAT * steps)
        return found.reshape(steps, REPEAT).mean(axis=1)

    # The model. Every array is (position, width).

    def _linear(self, name: str, x: np.ndarray) -> np.ndarray:
        out = x @ self._w[f"{name}.weight"].T
        bias = self._w.get(f"{name}.bias")
        return out if bias is None else out + bias

    def _block(self, name: str, x: np.ndarray) -> np.ndarray:
        inner = _silu(self._linear(f"{name}.hidden_layer", x))
        return self._linear(f"{name}.output_layer", inner) + self._linear(
            f"{name}.residual_layer", x
        )

    def _norm(self, name: str, x: np.ndarray) -> np.ndarray:
        size = np.sqrt(np.mean(x * x, axis=-1, keepdims=True) + EPSILON)
        return self._w[f"{name}.weight"] * (x / size)

    def _attention(
        self, name: str, x: np.ndarray, places: np.ndarray, counted: float
    ) -> np.ndarray:
        def heads(part: str) -> np.ndarray:  # (head, position, HEAD_SIZE)
            return self._linear(f"{name}.{part}", x).reshape(len(x), -1, HEAD_SIZE).swapaxes(0, 1)

        angle = places[:, None] * self._speeds
        cos, sin = np.cos(angle), np.sin(angle)

        def turned(y: np.ndarray) -> np.ndarray:
            one, two = np.split(y, 2, axis=-1)
            return np.concatenate((one * cos - two * sin, two * cos + one * sin), axis=-1)

        query = self._norm(f"{name}.q_norm", heads("q"))
        query = turned(query * counted * self._w[f"{name}.logn_gain"][:, None, None])
        scores = query @ turned(self._norm(f"{name}.k_norm", heads("k"))).swapaxes(1, 2)
        shares = np.exp(scores - scores.max(axis=-1, keepdims=True))
        shares /= shares.sum(axis=-1, keepdims=True)
        return self._linear(f"{name}.o", (shares @ heads("v")).swapaxes(0, 1).reshape(len(x), -1))

    def _run(self, history: np.ndarray, steps: int) -> np.ndarray:
        middle, scale = float(history.mean()), float(history.std())
        if history.min() == history.max():
            middle, scale = float(history[0]), 0.0
        scale = scale or 1e-5
        values = np.arcsinh((history - middle) / scale)

        # In patches of 16, with the gap at the start.
        gap = -len(values) % PATCH
        before = (len(values) + gap) // PATCH
        after = math.ceil(steps / PATCH)
        empty = np.zeros(after * PATCH, dtype=np.float32)
        clock = np.arange(-before * PATCH, after * PATCH, dtype=np.float32) / TIME_SCALE
        known = np.concatenate((np.zeros(gap), np.ones(len(values)), empty)).astype(np.float32)
        filled = np.concatenate((np.zeros(gap), values, empty)).astype(np.float32)
        patches = np.concatenate(
            [part.reshape(-1, PATCH) for part in (clock, filled, known)], axis=1
        )
        patches = self._block("input_patch_embedding", patches)

        # In front: twice "no text", and one that tells the size of the numbers.
        size = max(scale, 1e-3)
        about = [
            math.asinh(middle / size),
            math.copysign(math.log1p(abs(middle)), middle),
            math.log(size),
            float(scale < 1e-3),
            *_spreads(history, size),
        ]
        no_text = self._w["text.sentinel.weight"]
        frame = self._block("frame.mlp", np.array([about], dtype=np.float32))
        x = np.concatenate(
            (
                no_text,
                no_text,
                frame,
                patches[:before],
                self._w["shared.weight"][1:2],
                patches[before:],
            )
        )
        places = np.concatenate((np.full(3, -1), np.arange(len(x) - 3))).astype(np.float32)
        counted = 1 + math.log((len(x) - after) / COUNT_REFERENCE) / math.log(COUNT_REFERENCE)

        for n in range(self._layers):
            block = f"encoder.block.{n}.layer"
            y = self._norm(f"{block}.0.layer_norm", x)
            x = x + self._attention(f"{block}.0.self_attention", y, places, counted)
            # Attention between related series. With only one, it reads its own value.
            y = self._norm(f"{block}.1.layer_norm", x)
            y = self._linear(f"{block}.1.self_attention.v", y)
            x = x + self._linear(f"{block}.1.self_attention.o", y)
            y = _silu(self._linear(f"{block}.2.mlp.wi", self._norm(f"{block}.2.layer_norm", x)))
            x = x + self._linear(f"{block}.2.mlp.wo", y)
        x = self._norm("encoder.final_layer_norm", x[-after:])
        found = self._block("output_patch_embedding", x).reshape(after, self._levels, PATCH)
        found = found[:, self._levels // 2].reshape(-1)[:steps]
        return np.sinh(found) * scale + middle
