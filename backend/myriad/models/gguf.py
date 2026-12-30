"""Reads the descriptive fields at the start of a GGUF file.

Format: https://github.com/ggml-org/ggml/blob/master/docs/gguf.md
"""

import struct
from pathlib import Path
from typing import BinaryIO

from . import ModelError

_SIMPLE = {
    0: "B",
    1: "b",
    2: "H",
    3: "h",
    4: "I",
    5: "i",
    6: "f",
    7: "?",
    10: "Q",
    11: "q",
    12: "d",
}
_STRING, _ARRAY = 8, 9
_MAX_TEXT = 64 * 1024 * 1024
_MAX_FIELDS = 100_000


def _number(file: BinaryIO, kind: str):
    size = struct.calcsize("<" + kind)
    data = file.read(size)
    if len(data) != size:
        raise ValueError("file ends early")
    return struct.unpack("<" + kind, data)[0]


def _skip(file: BinaryIO, count: int, size: int) -> None:
    file.seek(count * size, 1)


def _text(file: BinaryIO) -> str:
    length = _number(file, "Q")
    if length > _MAX_TEXT:
        raise ValueError("text field is too long")
    return file.read(length).decode("utf-8", "replace")


def _value(file: BinaryIO, kind: int):
    if kind in _SIMPLE:
        return _number(file, _SIMPLE[kind])
    if kind == _STRING:
        return _text(file)
    if kind == _ARRAY:
        inner, count = _number(file, "I"), _number(file, "Q")
        if inner in _SIMPLE:
            _skip(file, count, struct.calcsize("<" + _SIMPLE[inner]))
        elif inner == _STRING:
            for _ in range(count):
                length = _number(file, "Q")
                file.seek(length, 1)
        else:
            raise ValueError("unsupported list")
        return None  # Lists (such as the vocabulary) are not needed.
    raise ValueError(f"unknown field type {kind}")


def read_fields(path: Path) -> dict:
    try:
        with path.open("rb") as file:
            if file.read(4) != b"GGUF":
                raise ValueError("not a GGUF file")
            if (version := _number(file, "I")) not in (2, 3):
                raise ValueError(f"GGUF version {version} is not supported")
            _number(file, "Q")  # number of tensors
            count = _number(file, "Q")
            if count > _MAX_FIELDS:
                raise ValueError("too many fields")
            fields = {}
            for _ in range(count):
                key = _text(file)
                fields[key] = _value(file, _number(file, "I"))
            return fields
    except (ValueError, OSError, struct.error, OverflowError) as error:
        raise ModelError("not_gguf", str(error)) from error


def summary(path: Path) -> dict:
    fields = read_fields(path)
    kind = fields.get("general.architecture")
    if not kind:
        raise ModelError("not_gguf", "the file does not say what kind of model it is")
    if fields.get("general.type", "model") != "model" or "split.count" in fields:
        raise ModelError("not_a_model", "this file is only a part of a model")
    return {
        "name": fields.get("general.name") or path.stem,
        "architecture": kind,
        "layers": fields.get(f"{kind}.block_count"),
        "context_limit": fields.get(f"{kind}.context_length"),
    }
