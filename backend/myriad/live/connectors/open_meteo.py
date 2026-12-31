"""Weather from Open-Meteo: where a place is, the forecast, and what the weather usually is.

Checked 2026-12-30: https://open-meteo.com/en/docs, /docs/geocoding-api, /docs/historical-weather-api and
/en/terms. No key. Free for use that is not commercial, up to 10 000 requests a day. The data is under
CC BY 4.0. Places come from GeoNames.
"""

import json
import unicodedata
from datetime import date, timedelta
from statistics import median
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from ...db.store import Settings
from ..base import Connector, Request
from ..net import Response

FORECAST_DAYS = 15  # it is 16, but a day can already have ended where the place is
YEARS = 10
AROUND = 3  # days before and after
RAINY = 1.0  # mm in a day
_DAILY = "temperature_2m_min,temperature_2m_max,precipitation_sum,wind_speed_10m_max"


def _plain(name: str) -> str:
    """Malmö is also written Malmo."""
    letters = unicodedata.normalize("NFKD", name.casefold())
    return " ".join("".join(c for c in letters if not unicodedata.combining(c)).split())


class PlaceInput(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    language: Literal["en", "sv"]


class Place(BaseModel):
    name: str
    country: str | None = None
    code: str | None = None
    latitude: float
    longitude: float
    people: int = 0


class Places(BaseModel):
    places: list[Place]

    def best(self, name: str, country: str | None) -> Place | None:
        """Only places with exactly this name, because the service also gives names that start with it, such
        as a mountain on Svalbard for Göteborg. The best known one, but a town in the user's own country comes first. A tiny place at home that
        happens to be called Paris does not."""
        same = [p for p in self.places if _plain(p.name) == _plain(name)]
        near = [p for p in same if p.code == country and p.people >= 500]
        return next(iter(near or same), None)


class PlaceSearch(Connector):
    name = "open_meteo_places"
    kind = "weather"
    description = "Finds where a place is"
    sends = "The name of the place"
    Input, Output = PlaceInput, Places
    seconds_between = 0.5
    fresh_seconds = 30 * 24 * 3600
    attribution = "GeoNames, through Open-Meteo"
    terms_url = "https://open-meteo.com/en/terms"
    helper = True

    def request(self, wanted: PlaceInput, settings: Settings, key: str | None) -> Request:
        query = httpx.QueryParams(
            name=wanted.name, count=10, language=wanted.language, format="json"
        )
        return Request(f"https://geocoding-api.open-meteo.com/v1/search?{query}")

    def read(self, response: Response) -> Places:
        found = json.loads(response.body).get("results") or []  # left out when nothing is found
        return Places(
            places=[
                Place(
                    name=p["name"],
                    country=p.get("country"),
                    code=p.get("country_code"),
                    latitude=p["latitude"],
                    longitude=p["longitude"],
                    people=p.get("population") or 0,
                )
                for p in found
            ]
        )


class Day(BaseModel):
    day: date
    low: float  # °C
    high: float
    rain: float | None = None  # mm, also as snow
    rain_chance: float | None = None  # percent
    wind: float | None = None  # m/s


class Forecast(BaseModel):
    days: list[Day]


class Usual(BaseModel):
    """What the same days of the year were like in earlier years."""

    first_year: int
    last_year: int
    low: float  # in the middle of all those days
    high: float
    rainy: float  # the share of days with rain or snow
    days: int


class WeatherInput(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    start: date
    end: date


class UsualInput(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    day: date
    last_year: int = Field(ge=1950, le=2100)


def _where(wanted) -> dict:
    # Two decimals is about a kilometre, which is as exact as the forecast is.
    return {"latitude": f"{wanted.latitude:.2f}", "longitude": f"{wanted.longitude:.2f}"}


def _days(response: Response) -> list[Day]:
    daily = json.loads(response.body)["daily"]
    empty = [None] * len(daily["time"])
    rows = zip(
        daily["time"],
        daily["temperature_2m_min"],
        daily["temperature_2m_max"],
        daily["precipitation_sum"],
        daily.get("precipitation_probability_max", empty),
        daily["wind_speed_10m_max"],
        strict=True,
    )
    return [
        Day(day=day, low=low, high=high, rain=rain, rain_chance=chance, wind=wind)
        for day, low, high, rain, chance, wind in rows
        if low is not None and high is not None
    ]


class OpenMeteo(Connector):
    name = "open_meteo"
    kind = "weather"
    description = "The weather forecast for up to 16 days"
    sends = "The name of the place, and then where it is on the map"
    Input, Output = WeatherInput, Forecast
    seconds_between = 0.5
    fresh_seconds = 3 * 3600
    attribution = "Open-Meteo"
    terms_url = "https://open-meteo.com/en/terms"

    def request(self, wanted: WeatherInput, settings: Settings, key: str | None) -> Request:
        query = httpx.QueryParams(
            **_where(wanted),
            daily=f"{_DAILY},precipitation_probability_max",
            wind_speed_unit="ms",
            timezone="auto",
            start_date=wanted.start.isoformat(),
            end_date=wanted.end.isoformat(),
        )
        return Request(f"https://api.open-meteo.com/v1/forecast?{query}")

    def read(self, response: Response) -> Forecast:
        days = _days(response)
        if not days:
            raise ValueError("no days")
        return Forecast(days=days)


class UsualWeather(Connector):
    name = "open_meteo_past"
    kind = "weather"
    description = "The weather on the same days in the last ten years"
    sends = "Where the place is on the map"
    Input, Output = UsualInput, Usual
    seconds_between = 0.5
    fresh_seconds = 30 * 24 * 3600
    attribution = "Open-Meteo"
    terms_url = "https://open-meteo.com/en/terms"
    helper = True

    def request(self, wanted: UsualInput, settings: Settings, key: str | None) -> Request:
        query = httpx.QueryParams(
            **_where(wanted),
            daily=_DAILY,
            wind_speed_unit="ms",
            timezone="auto",
            start_date=f"{wanted.last_year - YEARS + 1}-01-01",
            end_date=f"{wanted.last_year}-12-31",
        )
        return Request(
            f"https://archive-api.open-meteo.com/v1/archive?{query}", part=f"{wanted.day:%m-%d}"
        )

    def read(self, response: Response) -> Usual:
        raise NotImplementedError  # it depends on the day

    def answer(self, response: Response, wanted: UsualInput, settings: Settings) -> Usual:
        near = set()
        for year in range(wanted.last_year - YEARS, wanted.last_year + 2):
            # The 29th of February becomes the 28th.
            middle = (
                date(year, wanted.day.month, min(wanted.day.day, 28))
                if (wanted.day.month == 2)
                else wanted.day.replace(year=year)
            )
            near |= {middle + timedelta(days=n) for n in range(-AROUND, AROUND + 1)}
        days = [d for d in _days(response) if d.day in near and d.rain is not None]
        if len(days) < YEARS * 5:
            raise ValueError("too few days")
        return Usual(
            first_year=min(d.day.year for d in days),
            last_year=max(d.day.year for d in days),
            low=median(d.low for d in days),
            high=median(d.high for d in days),
            rainy=sum(d.rain >= RAINY for d in days) / len(days),
            days=len(days),
        )
