"""Addresses of the user's own that answer with JSON, such as a price service or a sensor at home.

The user gives the address and chooses the value from what it answers. A key is kept in the keychain and
is only put into the request when it is sent.
"""

import json
import re
from datetime import UTC, date, datetime

import httpx
from pydantic import BaseModel, Field

from ...db.store import CustomSource, Settings
from ...models import ModelError
from ..base import Connector, Request
from ..net import Response, origin

LEAVES_MAX = 300
TEXT_MAX = 200
_KEY = "{key}"
# A key written straight into the address would be shown and saved with it.
_SECRET = re.compile(r"key|token|secret|passw|auth|sig(?:nature)?$|appid", re.IGNORECASE)
_NOT_ALLOWED = {"host", "content-length", "transfer-encoding", "connection", "cookie", "user-agent"}


class CustomInput(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9]{8,32}$")


class Value(BaseModel):
    value: float | str
    day: date | None


class Leaf(BaseModel):
    """One value in an answer, and the way to it."""

    path: list[str | int]
    value: float | str


def key_name(source_id: str) -> str:
    return f"custom:{source_id}"


def check(source: CustomSource) -> None:
    """Refuses an address that would send or show something it should not."""
    origin(source.url.replace(_KEY, "key"))
    if source.header.lower() in _NOT_ALLOWED:
        raise ModelError("bad_header", source.header)
    query = httpx.URL(source.url.replace(_KEY, "")).params
    if any(value and _SECRET.search(name) for name, value in query.multi_items()):
        raise ModelError("key_in_address")
    if (_KEY in source.url) != (source.key_in == "address"):
        raise ModelError("key_place")
    if _KEY in str(source.url).partition("://")[2].partition("/")[0]:
        raise ModelError("bad_address")  # a key is never a part of whom it is sent to


def request_for(source: CustomSource, key: str | None) -> Request:
    check(source)
    url, headers = source.url, {"Accept": "application/json"}
    if key and source.key_in == "address":
        url = url.replace(_KEY, str(httpx.QueryParams(k=key))[2:])
    if key and source.key_in == "header":
        headers[source.header] = key
    return Request(
        url,
        headers=headers,
        allowed=origin(url) if source.local else None,
        part=json.dumps([source.path, source.day_path]),
    )


def _simple(value) -> float | str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        text = " ".join(value.split())[:TEXT_MAX]
        # Many services write numbers as text.
        return float(text) if re.fullmatch(r"-?\d{1,15}(?:\.\d+)?", text) else text or None
    return float(value) if isinstance(value, int | float) and abs(value) < 1e15 else None


def leaves(response: Response) -> list[Leaf]:
    """The values the user can choose from. Of a long list only the first ones and the last."""
    found: list[Leaf] = []

    def walk(node, path: list[str | int]) -> None:
        if len(found) >= LEAVES_MAX or len(path) > 20:
            return
        if isinstance(node, dict):
            for name, value in node.items():
                walk(value, [*path, name])
        elif isinstance(node, list):
            for n, value in enumerate(node[:3]):
                walk(value, [*path, n])
            if len(node) > 3:
                walk(node[-1], [*path, -1])
        elif (value := _simple(node)) is not None:
            found.append(Leaf(path=path, value=value))

    walk(json.loads(response.body), [])
    return found


def _at(node, path: list[str | int]):
    for step in path:
        if isinstance(step, int) != isinstance(node, list):
            raise ModelError("value_missing")
        try:
            node = node[step]
        except (KeyError, IndexError, TypeError) as error:
            raise ModelError("value_missing") from error
    return node


def _day(value) -> date | None:
    """A date, a date with a time, or seconds or milliseconds since 1970."""
    if isinstance(value, str) and (match := re.match(r"\d{4}-\d\d-\d\d", value)):
        try:
            return date.fromisoformat(match[0])
        except ValueError:
            return None
    seconds = _simple(value)
    if isinstance(seconds, float) and seconds > 1e8:
        return datetime.fromtimestamp(seconds / (1000 if seconds > 1e11 else 1), UTC).date()
    return None


class Custom(Connector):
    name = "custom"
    kind = "custom"
    description = "A value from an address of the user's own that answers with JSON"
    sends = "What the user has written in the address, and their key if there is one"
    Input, Output = CustomInput, Value
    seconds_between = 1
    fresh_seconds = 15 * 60
    attribution = "The service that the user has chosen"
    terms_url = None

    @staticmethod
    def _find(wanted: CustomInput, settings: Settings) -> CustomSource:
        found = next((s for s in settings.custom if s.id == wanted.id), None)
        if not found:
            raise ModelError("source_removed")
        return found

    def request(self, wanted: CustomInput, settings: Settings, key: str | None) -> Request:
        return request_for(self._find(wanted, settings), key)

    def key_name(self, wanted: CustomInput, settings: Settings) -> str | None:
        return key_name(wanted.id) if self._find(wanted, settings).key_in else None

    def read(self, response: Response) -> Value:
        raise NotImplementedError  # it depends on which source it is

    def answer(self, response: Response, wanted: CustomInput, settings: Settings) -> Value:
        source, data = self._find(wanted, settings), json.loads(response.body)
        value = _simple(_at(data, source.path))
        if value is None:
            raise ModelError("value_missing")
        day = _at(data, source.day_path) if source.day_path is not None else None
        return Value(value=value, day=_day(day))

    def refused(self, status: int) -> str | None:
        return "key_refused" if status in (401, 403) else None
