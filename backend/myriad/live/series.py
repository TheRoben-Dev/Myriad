"""Statistics over time, and the format that Eurostat and Statistics Sweden both answer in."""

import calendar
import json
import re
from datetime import date
from math import prod

from pydantic import BaseModel

from ..models import ModelError
from .net import Response


class Point(BaseModel):
    period: str  # as the source writes it, such as 2026-11, 2026M11, 2026-Q3, 2026-S1 or 2025
    value: float


class Series(BaseModel):
    points: list[Point]  # oldest first, without gaps

    @property
    def latest(self) -> Point:
        return self.points[-1]


def period_end(period: str) -> date:
    """The last day of a year, half-year, quarter or month."""
    match = re.fullmatch(r"(\d{4})(?:-?([MQSK]?)(\d{1,2}))?", period)
    if not match:
        raise ValueError("unknown period")
    year, kind, number = int(match[1]), match[2] or "M", int(match[3] or 12)
    months = {"M": 1, "Q": 3, "K": 3, "S": 6}[kind]
    month = number * months
    return date(year, month, calendar.monthrange(year, month)[1])


def series(points: list[Point]) -> Series:
    if not points:
        raise ModelError("no_statistic")
    return Series(points=sorted(points, key=lambda p: period_end(p.period)))


def json_stat(response: Response) -> Series:
    """JSON-stat 2.0 with one value for each period: https://json-stat.org/full/"""
    data = json.loads(response.body)
    names, sizes = data["id"], data["size"]
    times = (data.get("role") or {}).get("time") or [
        n for n in names if n.lower() in ("time", "tid")
    ]
    [time] = times
    if prod(size for name, size in zip(names, sizes, strict=True) if name != time) != 1:
        # More than one number for each period, so it is not known which one is meant.
        raise ModelError("no_statistic") if 0 in sizes else ValueError("not one series")
    index = data["dimension"][time]["category"]["index"]
    places = index if isinstance(index, dict) else {code: n for n, code in enumerate(index)}
    values = data["value"]
    if isinstance(values, list):
        values = {str(n): v for n, v in enumerate(values)}
    return series(
        [
            Point(period=period, value=values[str(n)])
            for period, n in places.items()
            if values.get(str(n)) is not None
        ]
    )
