"""The currency people normally use where this computer is set up."""

import locale
import re
import subprocess
import sys

_EURO = [
    "AT",
    "BE",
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
} | dict.fromkeys(_EURO, "EUR")  # fmt: skip


def currency_for(name: str | None) -> str | None:
    """`en_SE` and `sv-SE@calendar=iso8601` are both Sweden."""
    match = re.match(r"[a-zA-Z]{2,3}(?:[-_][A-Z][a-z]{3})?[-_]([A-Z]{2})\b", name or "")
    region = re.search(r"\brg=([a-z]{2})", name or "")  # set when region and language differ
    return _CURRENCIES.get(region[1].upper() if region else match[1] if match else "")


def local_currency() -> str | None:
    if sys.platform == "darwin":
        try:
            # An app started from Finder gets no LANG, so ask macOS itself.
            done = subprocess.run(
                ["/usr/bin/defaults", "read", "-g", "AppleLocale"],
                capture_output=True, text=True, timeout=5, check=False,
            )  # fmt: skip
        except (OSError, subprocess.TimeoutExpired):
            return None
        return currency_for(done.stdout.strip())
    return currency_for(locale.getlocale()[0])
