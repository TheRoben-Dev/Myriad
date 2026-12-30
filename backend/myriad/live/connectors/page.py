"""Reads one web page. Its text is taken out in a process of its own, as with the user's files."""

import json
import subprocess
import tempfile
from pathlib import Path

import httpx
from pydantic import BaseModel, Field

from ...config.live import PAGE_READ_SECONDS
from ...db.files import Passage
from ...db.store import Settings
from ...files.shelf import reader_command
from ...models import ModelError
from ..base import Connector, Request
from ..net import Response, origin

KINDS = {
    "text/html": ".html",
    "application/xhtml+xml": ".html",
    "text/plain": ".txt",
    "application/pdf": ".pdf",
}


class PageInput(BaseModel):
    url: str = Field(max_length=2000)


class Page(BaseModel):
    url: str
    site: str
    title: str
    published: str | None  # as the page says, YYYY-MM-DD
    passages: list[Passage]


def site_of(url: str) -> str:
    return httpx.URL(url).host.removeprefix("www.")


class WebPage(Connector):
    name = "page"
    kind = "page"
    description = "Reads the text of one web page or PDF"
    sends = "The address of the page. The website sees that someone visits, and from which network"
    Input, Output = PageInput, Page
    seconds_between = 1
    fresh_seconds = 24 * 3600
    attribution = "The website itself, named with its address and date"
    terms_url = None

    def request(self, wanted: PageInput, settings: Settings, key: str | None) -> Request:
        origin(wanted.url)
        return Request(str(httpx.URL(wanted.url).copy_with(fragment=None)))

    def read(self, response: Response) -> Page:
        if response.kind not in KINDS:
            raise ModelError("page_kind", site_of(response.url))
        with tempfile.TemporaryDirectory(prefix="myriad-") as folder:
            path = Path(folder) / f"page{KINDS[response.kind]}"
            path.write_bytes(response.body)
            try:
                # Its messages can quote the page, so they are not kept.
                done = subprocess.run(
                    [*reader_command(), str(path), folder],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=PAGE_READ_SECONDS,
                    check=False,
                )
            except subprocess.TimeoutExpired as error:
                raise ModelError("page_unreadable", site_of(response.url)) from error
            result = Path(folder) / "content.json"
            if done.returncode != 0 or not result.exists():
                raise ModelError("page_unreadable", site_of(response.url))
            content = json.loads(result.read_text(encoding="utf-8"))
        if content.get("error"):
            raise ModelError("page_empty", site_of(response.url))
        about = content.get("about", {})
        site = site_of(response.url)
        return Page(
            url=response.url,
            site=site,
            title=(about.get("title") or site)[:200],
            published=about.get("published"),
            passages=[Passage(**p) for p in content["passages"]],
        )
