"""Routes for live data in Settings: the sources, their keys, a test search, and the user's own sources."""

import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, SecretStr

from ..config.live import CUSTOM_MAX
from ..db.store import CustomSource, Store
from ..live.connectors import custom
from ..live.gateway import Live
from ..models import ModelError

# Always the same, so that a test says nothing about the user.
TEST_QUERY = "weather forecast"


class Key(BaseModel):
    # A SecretStr is never written out in an error or a log.
    key: SecretStr = Field(min_length=8, max_length=500)


class NewCustom(CustomSource):
    """`path` is missing until the user has chosen a value from the answer."""

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, pattern=r"^[a-z0-9]{8,32}$")
    path: list[str | int] | None = Field(default=None, max_length=20)
    key: SecretStr | None = Field(default=None, max_length=500)

    def parts(self) -> tuple[CustomSource, str | None]:
        source = CustomSource(**self.model_dump(exclude={"key", "path"}), path=self.path or [])
        custom.check(source)
        key = self.key.get_secret_value().strip() if self.key else None
        if bool(key) != bool(source.key_in):
            raise ModelError("key_missing")
        if key and not (key.isascii() and key.isprintable()):
            raise ModelError("bad_key")
        return source, key


def live_routes(live: Live, store: Store) -> APIRouter:
    routes = APIRouter(prefix="/live")

    def with_key(name: str) -> str:
        connector = live.connectors.get(name)
        if not connector or not connector.needs_key:
            raise HTTPException(404, "No source with a key has this name")
        return name

    @routes.get("")
    def sources() -> list[dict]:
        return [
            {
                "name": c.name,
                "kind": c.kind,
                "needs_key": c.needs_key,
                "fresh_seconds": c.fresh_seconds,
                "may_store": c.may_store,
                "attribution": c.attribution,
                "terms_url": c.terms_url,
            }
            for c in live.connectors.values()
            if not c.helper
        ]

    @routes.put("/keys/{name}", status_code=204)
    def save_key(name: str, given: Key) -> None:
        key = given.key.get_secret_value().strip()
        if not key.isascii() or not key.isprintable() or " " in key:
            raise ModelError("bad_key")
        live.keys.set(with_key(name), key)
        store.key_saved(name, True)

    @routes.delete("/keys/{name}", status_code=204)
    def remove_key(name: str) -> None:
        live.keys.remove(with_key(name))
        store.key_saved(name, False)

    @routes.post("/custom/look")
    def look(new: NewCustom) -> dict:
        """Asks the address once, so that the user can choose a value from the answer."""
        return {"values": live.look(*new.parts())}

    @routes.post("/custom", status_code=201)
    def add(new: NewCustom) -> dict:
        source, key = new.parts()
        if new.path is None:
            raise ModelError("value_missing")
        sources = store.settings().custom
        if len(sources) >= CUSTOM_MAX:
            raise ModelError("too_many_sources")
        source.id = uuid.uuid4().hex
        if key:
            live.keys.set(custom.key_name(source.id), key)
        store.save_custom([*sources, source])
        return {"id": source.id}

    @routes.delete("/custom/{source_id}", status_code=204)
    def remove(source_id: str) -> None:
        sources = store.settings().custom
        gone = next((s for s in sources if s.id == source_id), None)
        if not gone:
            raise HTTPException(404, "No such source")
        if gone.key_in:
            live.keys.remove(custom.key_name(source_id))
        store.save_custom([s for s in sources if s.id != source_id])

    @routes.post("/test")
    def test() -> dict:
        """Searches for the same words every time, to see that the service answers."""
        name = live.search_name()
        if not name:
            raise ModelError("no_search")
        got = live.fetch(name, {"query": TEST_QUERY}, fresh=True)
        return {"results": len(got.answer.results)}

    return routes
