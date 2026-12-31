"""Yearly statistics from the World Bank, for nearly every country.

Checked 2026-12-30: https://datahelpdesk.worldbank.org/knowledgebase/articles/889392 and 898581. No key.
The data is under CC BY 4.0, which asks for the source to be named.
"""

import json

from pydantic import BaseModel, Field

from ...db.store import Settings
from ...models import ModelError
from ..base import Connector, Request
from ..net import Response
from ..series import Point, Series, series


class WorldBankInput(BaseModel):
    table: str = Field(pattern=r"^[A-Z0-9.]{3,40}$")
    country: str = Field(pattern=r"^[A-Z]{2}$")


class WorldBank(Connector):
    name = "worldbank"
    kind = "statistic"
    description = "Yearly statistics for nearly all countries"
    sends = "Which statistic, and for which country"
    Input, Output = WorldBankInput, Series
    seconds_between = 1
    fresh_seconds = 7 * 24 * 3600
    attribution = "World Bank"
    terms_url = "https://data.worldbank.org/summary-terms-of-use"

    def request(self, wanted: WorldBankInput, settings: Settings, key: str | None) -> Request:
        return Request(
            f"https://api.worldbank.org/v2/country/{wanted.country}/indicator/{wanted.table}"
            "?format=json&mrnev=3"
        )

    def read(self, response: Response) -> Series:
        about, *rest = json.loads(response.body)
        if "message" in about:
            raise ModelError("no_statistic")
        return series(
            [
                Point(period=row["date"], value=row["value"])
                for row in (rest[0] if rest else None) or []
                if row["value"] is not None
            ]
        )
