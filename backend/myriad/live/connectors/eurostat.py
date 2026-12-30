"""Statistics from Eurostat, for countries in the EU and some of their neighbours.

Checked 2026-12-30: https://ec.europa.eu/eurostat/web/user-guides/data-browser/api-data-access and the
copyright notice, which allows reuse when the source is named. No key.
"""

import httpx
from pydantic import BaseModel, Field

from ...db.store import Settings
from ..base import Connector, Request
from ..net import Response
from ..series import Series, json_stat

URL = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data"
_ITS_OWN = {"GR": "EL", "GB": "UK"}  # the other codes are the usual ones


class EurostatInput(BaseModel):
    table: str = Field(pattern=r"^[a-z0-9_]{3,40}$")
    choices: dict[str, str]
    country: str = Field(pattern=r"^[A-Z]{2}$")


class Eurostat(Connector):
    name = "eurostat"
    kind = "statistic"
    description = "Official statistics for European countries, such as prices and unemployment"
    sends = "Which statistic, and for which country"
    Input, Output = EurostatInput, Series
    seconds_between = 1
    fresh_seconds = 24 * 3600
    attribution = "Eurostat"
    terms_url = "https://ec.europa.eu/eurostat/help/copyright-notice"

    def request(self, wanted: EurostatInput, settings: Settings, key: str | None) -> Request:
        query = httpx.QueryParams(
            {
                "format": "JSON",
                "lang": "EN",
                **wanted.choices,
                "geo": _ITS_OWN.get(wanted.country, wanted.country),
                # The latest periods can be empty for some countries.
                "lastTimePeriod": "8",
            }
        )
        return Request(f"{URL}/{wanted.table}?{query}")

    def read(self, response: Response) -> Series:
        return json_stat(response)

    def refused(self, status: int) -> str | None:
        return "no_statistic" if status in (400, 404) else None
