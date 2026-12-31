"""Sources that need no search: weather, official statistics and the user's own. Code decides which ones
could matter and what their figures mean. The model only says which of those would help."""

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from fnmatch import fnmatchcase
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..config.countries import CITIES, COUNTRIES, EUROPE, MORE_NAMES
from ..config.live import RATE_OLD_DAYS
from ..db.store import CustomSource
from ..live.connectors.open_meteo import AROUND, FORECAST_DAYS, Usual
from ..live.gateway import Fetched, Live
from ..live.series import period_end
from ..models import ModelError
from ..region import currency_in
from .currencies import RATE_LABEL
from .evidence import in_language, written_out
from .numbers import numbers_in
from .schemas import Evidence, Fact, Lookup, Online, Understanding, WeatherDay

FILE = Path(__file__).parent.parent / "config" / "statistics.json"

# Sends a request and gives the answer: the connector and its input.
Fetch = Callable[[str, dict], Fetched]

_OUTDOORS = re.compile(
    r"\b(?:outdoors?|outside|weather|hik(?:e|es|ing)|trek\w*|camp(?:ing)?|tent|picnic|barbecue|bbq|garden\w*|"
    r"marathon|race(?!\s+(?:for|to)\b)|cycl\w+|bike|sail\w*|kayak\w*|canoe\w*|ski(?:s|ing)?|climb\w*|beach|festival|fishing|"
    r"roof\w*|fence|fa[cç]ade|paint the (?:house|shed|barn)|plant(?:ing)?|harvest\w*|"
    r"ute|utomhus\w*|väder|vädret|vandr\w*|tält\w*|camp\w*|picknick\w*|grill\w*|trädgård\w*|maraton\w*|"
    r"\w*lopp|\w*loppet|cykl\w+|cykel\w*|segl\w*|paddl\w*|kajak\w*|skid\w*|klättr\w*|strand\w*|"
    r"\w*festival\w*|fiske\w*|\w*tak(?!\s+över\s+huvud)|\w*taket|staket\w*|fasad\w*|måla (?:om )?(?:huset|stugan|ladan|förrådet)|"
    r"plantera\w*|odla\w*|skörd\w*)\b",
    re.IGNORECASE,
)


_VAGUE = {"price", "prices", "cost", "costs", "today", "daily", "current", "value", "rate", "pris", "priset", "priser", "kostnad", "idag", "dagens", "aktuell", "aktuellt", "värde"}  # fmt: skip


class Table(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source: Literal["eurostat", "worldbank"]
    table: str
    choices: dict[str, str] = {}
    not_in: list[str] = []  # countries that are missing in the table

    @property
    def page(self) -> str:
        """Where a person can read the same figures."""
        if self.source == "eurostat":
            return f"https://ec.europa.eu/eurostat/databrowser/view/{self.table}/default/table"
        return f"https://data.worldbank.org/indicator/{self.table}"


class Statistic(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    # One from each group must be in the goal. A star stands for any ending.
    words: list[list[str]] = Field(min_length=1)
    label: dict[str, str]
    about: dict[str, str]
    unit: str
    old_after_days: int
    ahead_days: int = 0  # does not matter for goals that are nearer than this
    sources: list[Table] = Field(min_length=1)

    def fits(self, words: set[str], days: int | None) -> bool:
        return (days is None or days >= self.ahead_days) and all(
            any(fnmatchcase(word, pattern) for word in words for pattern in group)
            for group in self.words
        )

    def table_for(self, country: str) -> Table | None:
        """The first source that covers the country."""
        return next(
            (
                s
                for s in self.sources
                if country not in s.not_in and (s.source != "eurostat" or country in EUROPE)
            ),
            None,
        )


@lru_cache(maxsize=1)
def statistics() -> dict[str, Statistic]:
    listed = json.loads(FILE.read_text(encoding="utf-8"))["statistics"]
    return {s["id"]: Statistic(**s) for s in listed}


@dataclass(frozen=True)
class Option:
    """A source that could matter. The model sees `ref` and `text`."""

    ref: str
    text: str
    lookup: dict
    # The goal names no country that code knows, so the user's own is only right if it names no place.
    home: bool = False
    # The user's own source for just this. It is always proposed.
    sure: bool = False


def _names(statistic: Statistic, country: str, language: str) -> dict:
    """The parts of a request that depend on the country."""
    said = COUNTRIES[country][0 if language == "en" else 1]
    return {"country": country, "name": statistic.label[language].format(country=said)}


def in_country(option: Option, country: str, language: str) -> Option | None:
    """The same statistic for another country, if there is one."""
    statistic = statistics()[option.lookup["statistic"]]
    if not statistic.table_for(country):
        return None
    return replace(option, lookup=option.lookup | _names(statistic, country, language))


def _texts(understanding: Understanding) -> str:
    return " \n ".join(
        [
            understanding.target,
            *understanding.success,
            *understanding.constraints,
            *understanding.options,
            *understanding.matters,
        ]
    )


def day_named(understanding: Understanding, day: date) -> bool:
    """Whether the goal itself gives this day, besides the deadline."""
    text = _texts(understanding)
    return written_out(day, text, numbers_in(text))


def countries_in(text: str) -> set[str]:
    """The countries that a text names, also through a larger city."""
    said = text.casefold()
    return {
        code
        for code, names in COUNTRIES.items()
        for name in (*names, *MORE_NAMES.get(code, ()), *CITIES.get(code, ()))
        if re.search(rf"\b{re.escape(name.casefold().removeprefix('the '))}s?\b", said)
    }


def country_in(text: str, home: str | None) -> str | None:
    """The one country that the goal names, or else the user's own. Two are too many to choose from."""
    found = countries_in(text)
    if len(found) > 1:
        return None
    return found.pop() if found else home if home in COUNTRIES else None


def options(
    understanding: Understanding,
    today: date,
    language: str,
    home: str | None,
    custom: list[CustomSource],
    known: Iterable[str] = (),
    written: str = "",
) -> list[Option]:
    """What could be looked up for this goal. `known` are the keys of what is up to date already. `written`
    is the goal in the user's own words, because the description can lack something that matters here."""
    text, found = _texts(understanding), []
    words = set(re.findall(r"\w+", f"{text} {written}".lower()))
    until = understanding.deadline
    if until and until >= today and _OUTDOORS.search(text):
        what = (
            "the forecast until that day"
            if (until - today).days < FORECAST_DAYS
            else "what the weather usually is at that time of the year"
        )
        found.append(Option("W1", f"weather for a place, {what}", {"kind": "weather"}))
    # What the user has corrected in the description comes first.
    where_text = text if countries_in(text) else written
    at_home = not countries_in(where_text)
    if country := country_in(where_text, home):
        fitting = (
            s
            for s in statistics().values()
            if s.fits(words, (until - today).days if until else None)
        )
        for n, statistic in enumerate((s for s in fitting if s.table_for(country)), 1):
            where = "the country it is about" if at_home else COUNTRIES[country][0]
            label = statistic.label["en"].format(country=where)
            lookup = {"kind": "statistic", "statistic": statistic.id}
            lookup |= _names(statistic, country, language)
            found.append(Option(f"S{n}", f"{label}. {statistic.about['en']}", lookup, at_home))
    for n, source in enumerate(custom, 1):
        long = [w for w in re.findall(r"\w+", source.name.lower()) if len(w) > 3]
        same = {
            name
            for name in long
            for w in words
            if len(w) > 3 and (w.startswith(name) or name.startswith(w))
        }
        if same:
            # "Stockholm" or "price" alone does not say that it is about the same thing.
            sure = any(w not in _VAGUE and not countries_in(w) for w in same)
            lookup = {"kind": "custom", "custom": source.id, "name": source.name}
            found.append(
                Option(f"A{n}", f"the user's own source: {source.name}", lookup, sure=sure)
            )
    known = set(known)
    return [
        o
        for o in found
        if o.lookup["kind"] == "weather"
        or Lookup(number=0, status="proposed", **o.lookup).key not in known
    ]


# What is sent


def first_request(lookup: Lookup, live: Live) -> tuple[str, dict] | None:
    """The connector and its input. For the weather, the first of two requests."""
    if lookup.kind == "search":
        name = live.search_name()
        return (name, {"query": lookup.query}) if name else None
    if lookup.kind == "page":
        return "page", {"url": lookup.url}
    if lookup.kind == "rate":
        return "ecb", {"base": lookup.base, "quote": lookup.quote}
    if lookup.kind == "weather":
        return "open_meteo_places", {"name": lookup.place, "language": lookup.language or "en"}
    if lookup.kind == "custom":
        return "custom", {"id": lookup.custom}
    statistic = statistics().get(lookup.statistic or "")
    table = statistic and statistic.table_for(lookup.country or "")
    if not table:
        raise ModelError("no_statistic")
    wanted = {"table": table.table, "country": lookup.country}
    return table.source, wanted | ({"choices": table.choices} if table.choices else {})


def about(lookup: Lookup) -> str:
    """In words, for the model."""
    if lookup.kind == "weather":
        return f"weather in {lookup.place}"
    if lookup.kind == "rate":
        return f"{lookup.base} {lookup.quote}"
    return lookup.query or lookup.url or lookup.name or ""


# What comes back

_DATE = {
    "en": (
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
        "{day} {month}",
    ),
    "sv": (
        ["jan", "feb", "mars", "apr", "maj", "juni", "juli", "aug", "sep", "okt", "nov", "dec"],
        "{day} {month}",
    ),
}


def _day(day: date, language: str) -> str:
    months, order = _DATE[language]
    month = months[day.month - 1]
    return order.format(day=day.day, month=month.capitalize() if language == "en" else month)


def _number(value: float) -> str:
    return f"{round(value):d}"


def _forecast_text(days: list[WeatherDay], language: str) -> str:
    to, rain, wind = {
        "en": ("to", "rain or snow", "wind"),
        "sv": ("till", "regn eller snö", "vind"),
    }[language]
    lines = []
    for d in days:
        parts = [f"{_number(d.low)} {to} {_number(d.high)} °C"]
        if d.rain is not None:
            chance = f" ({_number(d.rain_chance)} %)" if d.rain_chance is not None else ""
            parts.append(f"{rain} {round(d.rain, 1):g} mm{chance}")
        if d.wind is not None:
            parts.append(f"{wind} {_number(d.wind)} m/s")
        lines.append(f"{_day(d.day, language)}: {', '.join(parts)}")
    return "; ".join(lines)


def _usual_text(usual: Usual, day: date, language: str) -> str:
    share = round(usual.rainy * 10)
    first, last = (_day(day + timedelta(days=n), language) for n in (-AROUND, AROUND))
    low, high = _number(usual.low), _number(usual.high)
    # Without the words, 5 of 10 was called a high chance of rain.
    even = 4 <= share <= 6
    if language == "sv":
        return (
            f"{first} till {last}, åren {usual.first_year} till {usual.last_year}: oftast {low} till "
            f"{high} °C, regn eller snö {share} av 10 dagar{', ungefär varannan dag' if even else ''}"
        )
    return (
        f"{first} to {last}, in {usual.first_year} to {usual.last_year}: mostly {low} to {high} °C, "
        f"rain or snow on {share} of 10 days{', about every other day' if even else ''}"
    )


def _fact(
    lookup: Lookup, got: Fetched, number: int, *, label: str, value: float | str, unit: str | None,
    name: str, place: str, online: dict,
) -> Fact:  # fmt: skip
    return Fact(
        number=number,
        source="web",
        status="known",  # the page says when it is old
        label=label,
        input="text" if isinstance(value, str) else "number",
        unit=unit,
        value=value,
        evidence=Evidence(
            file_id="",
            file=name,
            place=place,
            where="",
            scanned=False,
            certain=True,
            file_changed_at=(online["observed"] or got.fetched_at.date()).isoformat(),
            found_at=got.fetched_at.isoformat(),
            online=Online(fetched_at=got.fetched_at.isoformat(), key=lookup.key, **online),
        ),
    )


def _rate(lookup: Lookup, fetch: Fetch, number: int, language: str, today: date, **_) -> Fact:
    base, quote = lookup.base or "", lookup.quote or ""
    got = fetch("ecb", {"base": base, "quote": quote})
    old_after = got.answer.day + timedelta(days=RATE_OLD_DAYS)
    return _fact(
        lookup, got, number,
        label=RATE_LABEL[language].format(base=base, quote=quote),
        value=got.answer.between(base, quote),
        unit=f"{quote} per {base}",
        name="European Central Bank",
        place="rate",
        online={
            "source": "ecb", "url": got.url, "title": "Euro foreign exchange reference rates",
            "observed": got.answer.day, "old_after": old_after,
        },
    )  # fmt: skip


def _weather(
    lookup: Lookup, fetch: Fetch, number: int, language: str, today: date, home: str | None, **_
) -> Fact:
    until = lookup.until
    if not until or until < today:
        raise ModelError("day_passed")
    # Göteborg is only found under that name in Swedish, and Gothenburg in English, where the first one in
    # Swedish is a town in Nebraska. So both are tried until there is one in the user's own country.
    place = None
    for spoken in (language, "en" if language == "sv" else "sv"):
        wanted = {"name": lookup.place, "language": spoken}
        found = fetch("open_meteo_places", wanted).answer.best(lookup.place or "", home)
        if found and (not place or found.code == home):
            place = found
        if place and place.code == home:
            break
    if not place:
        raise ModelError("place_unknown")
    where = {"latitude": place.latitude, "longitude": place.longitude}
    # The place can have been found in the other language, so the country is named from the list.
    listed = COUNTRIES.get(place.code or "")
    country = listed[0 if language == "en" else 1] if listed else place.country
    named = f"{place.name}, {country}" if country else place.name
    about = {"source": "open_meteo", "url": "https://open-meteo.com/", "title": named}
    if (until - today).days < FORECAST_DAYS:
        got = fetch("open_meteo", where | {"start": today.isoformat(), "end": until.isoformat()})
        days = [WeatherDay(**d.model_dump()) for d in got.answer.days]
        day = got.fetched_at.date()
        label = {"en": "weather forecast for {0}", "sv": "väderprognos för {0}"}[language]
        value = _forecast_text(days, language)
        about |= {"observed": day, "old_after": day + timedelta(days=2), "days": days}
    else:
        # The archive is some days behind, so only whole years are used.
        wanted = {"day": until.isoformat(), "last_year": today.year - 1}
        got = fetch("open_meteo_past", where | wanted)
        label = {"en": "usual weather in {0}", "sv": "vanligt väder i {0}"}[language]
        value = _usual_text(got.answer, until, language)
        about |= {
            "observed": date(got.answer.last_year, 12, 31),
            "old_after": today + timedelta(days=365),
        }
    return _fact(
        lookup, got, number, label=label.format(named), value=value, unit=None, name="Open-Meteo",
        place="weather", online=about,
    )  # fmt: skip


def _statistic(lookup: Lookup, fetch: Fetch, number: int, language: str, today: date, **_) -> Fact:
    statistic = statistics().get(lookup.statistic or "")
    country = lookup.country or ""
    table = statistic and statistic.table_for(country)
    currency = currency_in(country)
    if not table or ("{currency}" in statistic.unit and not currency):
        raise ModelError("no_statistic")
    wanted = {"table": table.table, "country": country}
    got = fetch(table.source, wanted | ({"choices": table.choices} if table.choices else {}))
    latest = got.answer.latest
    observed = period_end(latest.period)
    span = {4: "year"}.get(len(latest.period)) or (
        "quarter" if "Q" in latest.period else "half" if "S" in latest.period else "month"
    )
    old_after = observed + timedelta(days=statistic.old_after_days)
    if table.source == "worldbank":
        old_after = observed + timedelta(days=800)  # yearly, and published during the next year
    return _fact(
        lookup, got, number,
        label=statistic.label[language].format(country=COUNTRIES[country][0 if language == "en" else 1]),
        value=round(latest.value, 2),
        unit=in_language(statistic.unit.format(currency=currency), language),
        name={"eurostat": "Eurostat", "worldbank": "World Bank"}[table.source],
        place="statistic",
        online={
            "source": table.source, "url": table.page, "title": statistic.about[language],
            "observed": observed, "old_after": old_after, "span": span,
        },
    )  # fmt: skip


def _custom(
    lookup: Lookup, fetch: Fetch, number: int, today: date, custom: list[CustomSource], **_
) -> Fact:
    source = next((s for s in custom if s.id == lookup.custom), None)
    if not source:
        raise ModelError("source_removed")
    got = fetch("custom", {"id": source.id})
    value, day = got.answer.value, got.answer.day
    return _fact(
        lookup, got, number, label=source.name, value=value,
        unit=source.unit if isinstance(value, float) else None, name=source.name, place="custom",
        online={
            "source": "custom", "url": got.url, "title": source.name, "observed": day,
            "old_after": got.fetched_at.date() + timedelta(days=2),
        },
    )  # fmt: skip


def look_up(
    lookup: Lookup,
    fetch: Fetch,
    number: int,
    language: str,
    today: date,
    home: str | None,
    custom: list[CustomSource],
) -> Fact:
    """The one fact that a rate, the weather, a statistic or a source of the user's own gives."""
    work = {"rate": _rate, "weather": _weather, "statistic": _statistic, "custom": _custom}
    return work[lookup.kind](
        lookup, fetch, number=number, language=language, today=today, home=home, custom=custom
    )


def number_for(lookup: Lookup, facts: list[Fact]) -> int:
    """A newer value takes the place of the old one."""
    for f in facts:
        online = f.source == "web" and f.evidence and f.evidence.online
        if not online:
            continue
        # Rates from before keys are known by their unit.
        if online.key == lookup.key or (
            lookup.kind == "rate" and f.unit == f"{lookup.quote} per {lookup.base}"
        ):
            return f.number
    return max((f.number for f in facts), default=0) + 1
