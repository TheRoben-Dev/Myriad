"""SearXNG, a search service that people run themselves.

Checked 2026-12-30: https://docs.searxng.org/dev/search_api.html. The JSON format is off by default
and answers 403 until it is added under `search: formats:` in settings.yml.
"""

import json

import httpx

from ...db.store import Settings
from ..base import Connector, Request
from ..net import Response, origin
from ..search import Result, Results, SearchInput, plain


class SearXNG(Connector):
    name = "searxng"
    kind = "search"
    description = "Web search through the user's own SearXNG"
    sends = "The search words, to the user's SearXNG, which passes them on to search engines"
    Input, Output = SearchInput, Results
    seconds_between = 1
    fresh_seconds = 6 * 3600
    attribution = "SearXNG"
    terms_url = "https://docs.searxng.org"

    def ready(self, settings: Settings) -> bool:
        return bool(settings.searxng_url)

    def request(self, wanted: SearchInput, settings: Settings, key: str | None) -> Request:
        address = (settings.searxng_url or "").rstrip("/").removesuffix("/search")
        query = httpx.QueryParams(q=wanted.query, format="json")
        local = origin(address) if settings.searxng_local else None
        return Request(f"{address}/search?{query}", allowed=local)

    def read(self, response: Response) -> Results:
        found = json.loads(response.body)["results"]
        return Results(
            results=[
                Result(
                    title=plain(r.get("title")),
                    url=r["url"],
                    text=plain(r.get("content")),
                    published=str(r.get("publishedDate") or "")[:10] or None,
                )
                for r in found
                if r.get("url")
            ]
        )

    def refused(self, status: int) -> str | None:
        return "searxng_json_off" if status == 403 else None
