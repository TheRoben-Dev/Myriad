"""Brave Search, with the user's own key.

Checked 2026-12-30: https://api-dashboard.search.brave.com/api-reference/web/search/post and the terms
of service, which do not allow that results are stored. They are therefore only kept in memory.
"""

import json

import httpx

from ...db.store import Settings
from ..base import Connector, Request
from ..net import Response
from ..search import Result, Results, SearchInput, plain


class Brave(Connector):
    name = "brave"
    kind = "search"
    description = "Web search through Brave, with an index of its own"
    sends = "The search words and the user's key, to Brave"
    Input, Output = SearchInput, Results
    needs_key = True
    seconds_between = 1.1
    fresh_seconds = 3600
    may_store = False
    attribution = "Brave Search"
    terms_url = "https://api-dashboard.search.brave.com/documentation/resources/terms-of-service"

    def request(self, wanted: SearchInput, settings: Settings, key: str | None) -> Request:
        query = httpx.QueryParams(
            q=wanted.query, count=10, country="ALL", result_filter="web", text_decorations="false"
        )
        return Request(
            f"https://api.search.brave.com/res/v1/web/search?{query}",
            headers={"X-Subscription-Token": key or "", "Accept": "application/json"},
        )

    def read(self, response: Response) -> Results:
        # Without any hits there is no `web` at all.
        found = (json.loads(response.body).get("web") or {}).get("results") or []
        return Results(
            results=[
                Result(
                    title=plain(r["title"]),
                    url=r["url"],
                    text=plain(r.get("description")),
                    published=str(r.get("page_age") or "")[:10] or None,
                )
                for r in found
            ]
        )

    def refused(self, status: int) -> str | None:
        return "key_refused" if status in (401, 403, 422) else None
