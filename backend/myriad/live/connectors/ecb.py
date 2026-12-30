"""Reference exchange rates from the European Central Bank.

Checked 2026-12-30: https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates
The same file is fetched for every currency, so the request says nothing about the user. New rates
come around 16:00 Central European Time on working days. They may be used freely if the source is named
and changes are stated, such as a rate calculated between two currencies that are not the euro.
"""

from datetime import date

from defusedxml.ElementTree import fromstring
from pydantic import BaseModel, Field

from ...db.store import Settings
from ...models import ModelError
from ..base import Connector, Request
from ..net import Response

URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
CURRENCIES = frozenset(
    [
        "EUR",
        "USD",
        "JPY",
        "CZK",
        "DKK",
        "GBP",
        "HUF",
        "PLN",
        "RON",
        "SEK",
        "CHF",
        "ISK",
        "NOK",
        "TRY",
        "AUD",
        "BRL",
        "CAD",
        "CNY",
        "HKD",
        "IDR",
        "ILS",
        "INR",
        "KRW",
        "MXN",
        "MYR",
        "NZD",
        "PHP",
        "SGD",
        "THB",
        "ZAR",
    ]
)


class RateInput(BaseModel):
    base: str = Field(pattern=r"^[A-Z]{3}$")
    quote: str = Field(pattern=r"^[A-Z]{3}$")


class Rates(BaseModel):
    day: date
    per_euro: dict[str, float]

    def between(self, base: str, quote: str) -> float:
        """How many `quote` one `base` costs."""
        for currency in (base, quote):
            if currency not in self.per_euro:
                raise ModelError("unknown_currency", currency)
        return float(f"{self.per_euro[quote] / self.per_euro[base]:.6g}")


class ECB(Connector):
    name = "ecb"
    kind = "rate"
    description = "Reference exchange rates between the euro and 29 other currencies, once a day"
    sends = "Nothing about the user. The same file is fetched for all currencies"
    Input, Output = RateInput, Rates
    seconds_between = 1
    fresh_seconds = 3 * 3600
    attribution = "European Central Bank"
    terms_url = "https://www.ecb.europa.eu/services/disclaimer/html/index.en.html"

    def request(self, wanted: RateInput, settings: Settings, key: str | None) -> Request:
        return Request(URL)

    def read(self, response: Response) -> Rates:
        root = fromstring(response.body)
        day = next(e.attrib["time"] for e in root.iter() if "time" in e.attrib)
        rates = {
            e.attrib["currency"]: float(e.attrib["rate"])
            for e in root.iter()
            if "currency" in e.attrib
        }
        if not rates or min(rates.values()) <= 0:
            raise ValueError("no rates")
        return Rates(day=date.fromisoformat(day), per_euro=rates | {"EUR": 1.0})
