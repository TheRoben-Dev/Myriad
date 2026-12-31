"""Finds series of numbers over time in the user's tables, and reads them without the model.

The model only says which series the goal depends on and how to count it. The query, the periods and what
to do about gaps are decided here, so a forecast never rests on a query that nobody has checked.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

from ..config.forecast import (
    CHOICES_MAX,
    GAPS_MAX,
    HISTORY_MAX,
    HISTORY_MIN,
    SEASON,
    SHOWN_MAX,
    STEPS_WANTED,
    STEPS_WITHOUT_DEADLINE,
    TESTS_FOR_CHANCE,
)
from ..db.files import StoredFile
from ..files.tables import BadQuery, literal, quoted
from ..forecast.backtest import Result, backtest, first_test, steps_possible
from ..forecast.methods import Method
from .schemas import Ahead, Fact, Forecast, ForecastChance, PickedSeries, Seen, Understanding
from .units import amount, period_of, without_period

PERIODS = ("day", "week", "month", "year")
_NUMBERS = (
    "INTEGER",
    "BIGINT",
    "SMALLINT",
    "TINYINT",
    "HUGEINT",
    "UINTEGER",
    "UBIGINT",
    "DOUBLE",
    "FLOAT",
    "DECIMAL",
)
_YEAR = re.compile(r"(?i)^(?:year|år|yr|season|säsong)$")
Query = Callable[[str], list[tuple]]


@dataclass(frozen=True)
class Series:
    """A column of numbers with a column of dates beside it."""

    ref: str
    file: StoredFile
    query: Query
    table: str
    dates: str
    day: str  # the date as SQL
    values: str
    signed: bool  # both money in and money out
    rows: int
    first: date
    last: date
    average: float
    groups: dict[str, list[str]] = field(
        default_factory=dict
    )  # columns with a few different values

    @property
    def key(self) -> str:
        return f"{self.file.name}/{self.table}/{self.dates}/{self.values}"


def _day_of(table: str, column: dict, query: Query) -> str | None:
    """SQL for the date in a column, or None if it holds something else."""
    kind, name = column["type"], quoted(column["name"])
    if kind.startswith(("DATE", "TIMESTAMP")):
        return f"CAST({name} AS DATE)"
    if kind == "VARCHAR":
        [(filled, months, days)] = query(
            f"SELECT count({name}), count(*) FILTER (regexp_full_match(trim({name}), '\\d{{4}}-\\d\\d')), "
            f"count(TRY_CAST({name} AS DATE)) FROM {quoted(table)}"
        )
        if filled and months == filled:
            return f"TRY_CAST(trim({name}) || '-01' AS DATE)"
        return f"TRY_CAST({name} AS DATE)" if filled and days == filled else None
    if kind.startswith(_NUMBERS) and _YEAR.match(column["name"].strip()):
        low, high, _ = _about(table, column["name"], query)
        if low is not None and 1900 <= low <= high <= 2100:
            return f"make_date(CAST({name} AS INT), 1, 1)"
    return None


def _about(table: str, column: str, query: Query) -> tuple:
    c = quoted(column)
    return query(f"SELECT min({c}), max({c}), avg({c}) FROM {quoted(table)}")[0]


def find(
    sources: list[tuple[StoredFile, Query]], today: date, left_out: list[str] = ()
) -> list[Series]:
    """Everything that could be forecast, from files that are read."""
    found: list[Series] = []
    for file, query in sources:
        for table in file.tables:
            try:
                found += _in_table(file, table, query, today)
            except BadQuery:
                continue  # one odd table must not stop the plan
    found = [s for s in found if s.key not in left_out][:CHOICES_MAX]
    return [Series(**vars(s) | {"ref": f"S{n}"}) for n, s in enumerate(found, 1)]


def _in_table(file: StoredFile, table: dict, query: Query, today: date) -> list[Series]:
    columns, name = table["columns"], table["name"]
    days = {c["name"]: day for c in columns if (day := _day_of(name, c, query))}
    groups = {
        c["name"]: [v for v in c["common"] if isinstance(v, str) and not v.endswith("…")]
        for c in columns
        if c.get("common") and c["name"] not in days and c["different"] > 1
    }
    found = []
    for column, day in days.items():
        [(first, last, different)] = query(
            f"SELECT min(d), max(d), count(DISTINCT d) FROM (SELECT {day} AS d FROM {quoted(name)}) "
            f"WHERE d < {literal(today)}"
        )
        if not first or different < 3:
            continue
        for c in columns:
            if c["name"] in days or not c["type"].startswith(_NUMBERS) or c["different"] < 2:
                continue
            low, high, average = _about(name, c["name"], query)
            found.append(
                Series(
                    ref="", file=file, query=query, table=name, dates=column, day=day, values=c["name"],
                    signed=low < 0 < high, rows=table["rows"],
                    first=date.fromisoformat(first), last=date.fromisoformat(last),
                    average=average, groups=groups,
                )
            )  # fmt: skip
    return found


# Checking what the model picked


def problems(picked: PickedSeries, series: dict[str, Series], facts: list[Fact]) -> list[str]:
    one = series.get(picked.series)
    if not one:
        return [f"There is no series {picked.series}"]
    found, name = [], picked.series
    if picked.only is not None and not _group(one, picked.only):
        found.append(f'{name}: only must be one of the listed groups, or null, not "{picked.only}"')
    if picked.rows != "all" and not one.signed:
        found.append(f'{name}: rows must be "all", because the numbers are not both plus and minus')
    if picked.counts == "total" and picked.each_period not in ("sum", "count"):
        found.append(f'{name}: only "sum" and "count" can be added up to a total')
    if not picked.unit.strip():
        found.append(f"{name}: unit is empty")
    if picked.aim and not picked.direction:
        found.append(f"{name}: direction is missing")
    known = {f.ref: f for f in facts if f.status == "known" and isinstance(f.value, int | float)}
    for which in ("aim", "so_far"):
        ref = getattr(picked, which)
        if ref and ref not in known:
            found.append(f"{name}: {which} must be a fact with a known number, or null")
        elif ref and in_unit(known[ref], picked) is None:
            found.append(
                f"{name}: {which} is {ref}, which is in {known[ref].unit or 'no unit'}. That cannot be "
                f'compared with a {picked.counts} in "{picked.unit}". Choose another fact or null'
            )
    return found


def _group(series: Series, value: str) -> str | None:
    """The column that has this value."""
    return next((c for c, values in series.groups.items() if value in values), None)


def in_unit(fact: Fact, picked: PickedSeries) -> float | None:
    """The fact in the unit of the forecast. None if they cannot be compared: 3 000 SEK per month is
    neither a total nor a balance."""
    unit = without_period(picked.unit) if picked.each_period in ("sum", "count") else picked.unit
    wanted, given = amount(1, unit), amount(float(fact.value), fact.unit)
    if picked.counts == "level" and picked.each_period in ("sum", "count"):
        # What each month adds up to is only comparable with something per month.
        if not (period := period_of(fact.unit)):
            return None
        wanted = wanted.times(amount(1, period), -1)
    return given.value / wanted.value if given.dimensions == wanted.dimensions else None


# Reading


def _next(start: date, period: str, steps: int = 1) -> date:
    if period in ("day", "week"):
        return start + timedelta(days=steps * (7 if period == "week" else 1))
    months = start.year * 12 + start.month - 1 + steps * (12 if period == "year" else 1)
    return date(months // 12, months % 12 + 1, 1)


def _start(day: date, period: str) -> date:
    if period == "day":
        return day
    if period == "week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1) if period == "month" else day.replace(month=1, day=1)


def _steps_to(start: date, period: str, until: date) -> int:
    """How many periods have most of their days before `until`, counted from `start`."""
    steps = 0
    while True:
        begins, ends = _next(start, period, steps), _next(start, period, steps + 1)
        if (until - begins).days + 1 <= (ends - begins).days / 2:
            return steps
        steps += 1


@dataclass(frozen=True)
class Calendar:
    """When the table has rows. An export of payments has them now and then, and a day without any is a day
    without payments. A table with a row for each month has them evenly, and one that is missing is unknown."""

    first: date
    last: date
    gap: float  # the usual number of days between two dates
    even: bool

    @property
    def finest(self) -> str:
        limits = (("day", 1.5), ("week", 10), ("month", 45))
        return next((period for period, days in limits if self.gap <= days), "year")


def _calendar(series: Series, today: date) -> Calendar:
    rows = series.query(
        f"SELECT d, count(*) FROM (SELECT {series.day} AS d FROM {quoted(series.table)}) "
        f"WHERE d < {literal(today)} GROUP BY 1 ORDER BY 1"
    )
    days = np.array([date.fromisoformat(d).toordinal() for d, _ in rows])
    gaps = np.diff(days)
    usual = float(np.median(gaps))
    near = np.abs(gaps - usual) <= (0 if usual < 7 else 0.1 * usual)
    once = sum(n == 1 for _, n in rows) / len(rows)
    first, last = date.fromordinal(int(days[0])), date.fromordinal(int(days[-1]))
    return Calendar(first, last, usual, bool(near.mean() >= 0.8 and once >= 0.8))


def _read(
    series: Series, picked: PickedSeries, period: str, calendar: Calendar, today: date
) -> tuple[date, np.ndarray] | None:
    """Every complete period, oldest first, and when the first one starts. None if too many are missing."""
    value, where = quoted(series.values), [f"d < {literal(today)}", "v IS NOT NULL"]
    if picked.only is not None:
        where.append(f"{quoted(_group(series, picked.only))} = {literal(picked.only)}")
    if picked.rows != "all":
        where.append("v > 0" if picked.rows == "in" else "v < 0")
    sign = "-" if picked.rows == "out" else ""
    counted = {
        "sum": f"{sign}sum(v)", "average": f"{sign}avg(v)", "last": f"{sign}arg_max(v, d)", "count": "count(*)",
    }[picked.each_period]  # fmt: skip
    rows = series.query(
        f"SELECT CAST(date_trunc('{period}', d) AS DATE) AS p, {counted} FROM "
        f"(SELECT *, {series.day} AS d, {value} AS v FROM {quoted(series.table)}) "
        f"WHERE {' AND '.join(where)} GROUP BY 1 ORDER BY 1"
    )
    values = {date.fromisoformat(start): float(v) for start, v in rows if v is not None}
    adds = picked.each_period in ("sum", "count")
    if not values:
        return None
    begin, end = min(values), max(values)
    if adds and not calendar.even:
        # The file covers these days, whether or not it has a payment of this kind on them.
        begin, end = _start(calendar.first, period), _start(calendar.last, period)
        late = timedelta(days=max(3, 2 * calendar.gap))
        if calendar.first - begin > late:
            begin = _next(begin, period)
        if _next(end, period) - calendar.last > late:
            end = _next(end, period, -1)
    while _next(end, period) > today:
        end = _next(end, period, -1)
    if end < begin:
        return None
    starts = [begin]
    while starts[-1] < end:
        starts.append(_next(starts[-1], period))
    starts = starts[-HISTORY_MAX[period] :]
    found = np.array([values.get(s, np.nan) for s in starts])
    missing = np.isnan(found)
    if adds and not calendar.even:
        found[missing] = 0
    elif missing.mean() > GAPS_MAX or missing.all():
        return None
    elif missing.any():
        places = np.arange(len(found))
        found[missing] = np.interp(places[missing], places[~missing], found[~missing])
    return starts[0], found


# Forecasting


@dataclass(frozen=True)
class _Try:
    period: str
    start: date
    values: np.ndarray
    steps: int  # until the deadline
    skip: int  # of them, how many have passed already

    @property
    def possible(self) -> int:
        return steps_possible(len(self.values))

    def good(self) -> bool:
        season = SEASON[self.period]
        if not STEPS_WANTED <= self.steps - self.skip or self.steps > self.possible:
            return False
        room = len(self.values) - first_test(len(self.values), self.steps, season)
        return room >= TESTS_FOR_CHANCE * self.steps


def _best(tries: list[_Try]) -> _Try:
    """Long periods first: they even out what changes from day to day. A shorter one is used when the
    deadline is near. If nothing reaches the deadline, the one that gets the furthest."""
    for one in tries:
        if one.good():
            return one
    for one in tries:
        if one.skip < one.steps <= one.possible:
            return one
    days = {"day": 1, "week": 7, "month": 30, "year": 365}
    return max(tries, key=lambda t: (t.possible - t.skip) * days[t.period])


def forecast(
    picked: PickedSeries,
    series: Series,
    understanding: Understanding,
    facts: list[Fact],
    today: date,
    models: dict[str, Method],
) -> Forecast | None:
    """None if the deadline is so close that there is nothing to forecast."""
    known = {f.ref: f for f in facts}
    aim, so_far = known.get(picked.aim or ""), known.get(picked.so_far or "")
    adds, total = picked.each_period in ("sum", "count"), picked.counts == "total"
    calendar = _calendar(series, today)
    finest = PERIODS.index(calendar.finest)
    forced = period_of(aim.unit) if aim and adds and not total else None
    if forced:
        # An aim per month is compared with months.
        periods = [forced] if PERIODS.index(forced) >= finest else []
    elif adds and not total:
        # What a period adds up to depends on how long it is, so the usual one is used.
        periods = ["month" if finest <= PERIODS.index("month") else "year"]
    else:
        periods = [p for p in ("month", "week", "day") if PERIODS.index(p) >= finest] or ["year"]
    unit = without_period(picked.unit) if adds else picked.unit

    def made(state: str, period: str, **more) -> Forecast:
        return Forecast(
            key=series.key, label=picked.label, unit=unit, file=series.file.name, table=series.table,
            date_column=series.dates, value_column=series.values, only=picked.only, rows=picked.rows,
            each_period=picked.each_period, counts=picked.counts, state=state, period=period,
            **{"periods": 0, "history": []} | more,
        )  # fmt: skip

    tries = []
    for period in periods:
        if read := _read(series, picked, period, calendar, today):
            start, values = read
            after = _next(start, period, len(values))
            steps = STEPS_WITHOUT_DEADLINE[period] + (skip := _steps_to(after, period, today))
            if understanding.deadline:
                steps = _steps_to(after, period, understanding.deadline)
            tries.append(_Try(period, start, values, steps, skip if total else 0))
    if not tries:
        return made("gaps", (periods or [calendar.finest])[0])
    if all(t.steps <= t.skip or t.steps < 1 for t in tries):
        return None
    chosen = _best([t for t in tries if t.steps > t.skip])
    period, size = chosen.period, len(chosen.values)
    shown = [
        Seen(start=_next(chosen.start, period, n), value=float(chosen.values[n]))
        for n in range(max(0, size - SHOWN_MAX), size)
    ]
    about = {"period": period, "periods": size, "history": shown}
    steps = min(chosen.steps, chosen.possible)
    if size < HISTORY_MIN or steps <= chosen.skip:
        return made("too_short", **about)
    result = backtest(chosen.values, steps, SEASON[period], models, total=total, skip=chosen.skip)
    if not result:
        return made("too_short", **about)
    base = in_unit(so_far, picked) if so_far and total else None
    first = _next(chosen.start, period, size)
    about |= {
        "until": _next(first, period, steps) - timedelta(days=1), "whole_way": steps == chosen.steps,
        "aim": in_unit(aim, picked) if aim else None, "direction": picked.direction if aim else None,
        "so_far": base, "method": result.method, "error": result.error,
        "simple_method": result.simple_method, "simple_error": result.simple_error, "tried": result.tried,
        "tests": result.tests, "inside": result.inside, "ranged": result.ranged,
    }  # fmt: skip
    if result.state == "unreliable":
        return made("unreliable", **about)
    about["ahead"] = _ahead(
        result, first, period, chosen.skip, base or 0, positive=_positive(picked, chosen)
    )
    share = None
    if aim and understanding.deadline and steps == chosen.steps:
        share = result.chance(about["aim"] - (base or 0), picked.direction == "at_least")
    if share:
        about["chance"] = ForecastChance(low=share[0], middle=share[1], high=share[2])
    return made(result.state if share else "range", **about)


def _positive(picked: PickedSeries, chosen: _Try) -> bool:
    """A number of visits, or a weight that has never been below zero, is not forecast to be."""
    return picked.each_period == "count" or bool((chosen.values >= 0).all())


def _ahead(
    result: Result, first: date, period: str, skip: int, base: float, *, positive: bool
) -> list[Ahead]:
    found = []
    for n in range(skip, len(result.middle)):
        ends = [float(x[n]) for x in (result.low, result.middle, result.high)]
        low, middle, high = (base + (max(0.0, x) if positive else x) for x in ends)
        found.append(Ahead(start=_next(first, period, n), low=low, middle=middle, high=high))
    return found
