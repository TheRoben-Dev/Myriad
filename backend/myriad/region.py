"""The currency people normally use where this computer is set up."""

import locale
import re
import subprocess
import sys
from functools import lru_cache

_EURO = [
    "AT",
    "BE",
    "BG",
    "CY",
    "DE",
    "EE",
    "ES",
    "FI",
    "FR",
    "GR",
    "HR",
    "IE",
    "IT",
    "LT",
    "LU",
    "LV",
    "MT",
    "NL",
    "PT",
    "SI",
    "SK",
]
_CURRENCIES = {
    "SE": "SEK", "NO": "NOK", "DK": "DKK", "IS": "ISK", "GB": "GBP", "US": "USD", "CA": "CAD",
    "AU": "AUD", "NZ": "NZD", "CH": "CHF", "PL": "PLN", "CZ": "CZK", "HU": "HUF", "JP": "JPY",
    "RO": "RON",
} | dict.fromkeys(_EURO, "EUR")  # fmt: skip


def region_of(name: str | None) -> str | None:
    """`en_SE` and `sv-SE@calendar=iso8601` are both Sweden."""
    match = re.match(r"[a-zA-Z]{2,3}(?:[-_][A-Z][a-z]{3})?[-_]([A-Z]{2})\b", name or "")
    region = re.search(r"\brg=([a-z]{2})", name or "")  # set when region and language differ
    return region[1].upper() if region else match[1] if match else None


def currency_for(name: str | None) -> str | None:
    return currency_in(region_of(name))


def currency_in(country: str | None) -> str | None:
    return _CURRENCIES.get(country or "")


def _local_name() -> str | None:
    if sys.platform == "darwin":
        try:
            # An app started from Finder gets no LANG, so ask macOS itself.
            done = subprocess.run(
                ["/usr/bin/defaults", "read", "-g", "AppleLocale"],
                capture_output=True, text=True, timeout=5, check=False,
            )  # fmt: skip
        except (OSError, subprocess.TimeoutExpired):
            return None
        return done.stdout.strip()
    return locale.getlocale()[0]


def local_currency() -> str | None:
    return currency_for(_local_name())


@lru_cache(maxsize=1)
def local_country() -> str | None:
    """Two letters, such as SE."""
    return region_of(_local_name())
