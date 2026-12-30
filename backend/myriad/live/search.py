"""What every web search takes and gives, whichever service is used."""

import html
import re

from pydantic import BaseModel, Field


class SearchInput(BaseModel):
    query: str = Field(min_length=2, max_length=300)


class Result(BaseModel):
    title: str
    url: str
    text: str = ""
    published: str | None = None


class Results(BaseModel):
    results: list[Result]


def plain(text: str | None) -> str:
    """Search services mark the matching words with tags."""
    return " ".join(html.unescape(re.sub(r"<[^>]*>", "", text or "")).split())[:400]
