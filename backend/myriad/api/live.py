"""Routes for live data in Settings: the sources, their keys, and a test search."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, SecretStr

from ..db.store import Store
from ..live.gateway import Live
from ..models import ModelError

# Always the same, so that a test says nothing about the user.
TEST_QUERY = "weather forecast"


class Key(BaseModel):
    # A SecretStr is never written out in an error or a log.
    key: SecretStr = Field(min_length=8, max_length=500)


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

    @routes.post("/test")
    def test() -> dict:
        """Searches for the same words every time, to see that the service answers."""
        name = live.search_name()
        if not name:
            raise ModelError("no_search")
        got = live.fetch(name, {"query": TEST_QUERY}, fresh=True)
        return {"results": len(got.answer.results)}

    return routes
