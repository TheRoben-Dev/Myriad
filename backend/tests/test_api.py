import pytest
from conftest import FakeKeys, FakeWeb, wait_for, write_gguf
from fastapi.testclient import TestClient

from myriad.api.app import APP_ORIGIN, DEV_ORIGIN, create_app
from myriad.db.files import FileStore
from myriad.db.plans import PlanStore
from myriad.files.shelf import Shelf
from myriad.inference.llama import LlamaBackend
from myriad.inference.runtime import Runtime
from myriad.live.gateway import Live
from myriad.models.catalog import load_catalog
from myriad.models.library import Library
from myriad.planning.planner import Planner
from myriad.planning.watching import Watcher

TOKEN = "t" * 64
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def client(tmp_path, store, fake_engine):
    library = Library(store, load_catalog(), tmp_path / "models")
    runtime = Runtime(
        LlamaBackend(fake_engine.folder), library, load_catalog(),
        unified=lambda: True, idle_seconds=lambda: 300,
    )  # fmt: skip
    shelf = Shelf(FileStore(store.db), tmp_path / "files")
    live = Live(store.db, store.settings, FakeKeys(), FakeWeb())
    planner = Planner(PlanStore(store.db), runtime, shelf, live)
    app = create_app(
        store.db, TOKEN, "127.0.0.1:5000", library, runtime, planner, shelf,
        Watcher(store.db, planner),
    )  # fmt: skip
    app.state.live = live
    yield TestClient(app, base_url="http://127.0.0.1:5000")
    runtime.close()
    shelf.close()


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer nope"}, {"Authorization": TOKEN}]
)
@pytest.mark.parametrize("path", ["/health", "/projects", "/models", "/missing"])
def test_token_is_required(client, path, headers):
    assert client.get(path, headers=headers).status_code == 401


def test_other_host_is_refused(client):
    assert client.get("/health", headers=AUTH | {"Host": "evil.example:5000"}).status_code == 403


def test_only_the_app_may_call_from_a_browser(client):
    ask = {
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization",
    }
    allowed = client.options("/health", headers=ask | {"Origin": APP_ORIGIN})
    assert allowed.headers["access-control-allow-origin"] == APP_ORIGIN
    for origin in ("https://evil.example", DEV_ORIGIN):
        refused = client.options("/health", headers=ask | {"Origin": origin})
        assert "access-control-allow-origin" not in refused.headers


def test_projects(client):
    assert client.post("/projects", json={"goal": "   "}, headers=AUTH).status_code == 422
    made = client.post("/projects", json={"goal": "Learn Swedish"}, headers=AUTH)
    assert made.status_code == 201
    assert [p["goal"] for p in client.get("/projects", headers=AUTH).json()] == ["Learn Swedish"]
    url = f"/projects/{made.json()['id']}"
    assert client.delete(url, headers=AUTH).status_code == 204
    assert client.delete(url, headers=AUTH).status_code == 404


def test_settings_reject_unknown_values(client):
    assert client.put("/settings", json={"theme": "pink"}, headers=AUTH).status_code == 422
    assert client.put("/settings", json={"colour": "red"}, headers=AUTH).status_code == 422
    saved = client.put("/settings", json={"theme": "dark", "language": "sv"}, headers=AUTH)
    assert client.get("/settings", headers=AUTH).json() == saved.json()


def test_models_from_import_to_delete(client, tmp_path):
    def get():
        return client.get("/models", headers=AUTH).json()

    listed = get()
    assert {m["state"] for m in listed["models"]} == {"not_installed"}
    assert listed["folder_is_default"] and listed["folder_free"] > 0
    path = write_gguf(tmp_path / "mine.gguf", name="Mine")
    made = client.post("/models/import", json={"path": str(path)}, headers=AUTH).json()["id"]
    assert client.post(f"/models/{made}/load", json={}, headers=AUTH).status_code == 202
    wait_for(lambda: get()["runtime"]["state"] == "loaded")
    assert next(m for m in get()["models"] if m["id"] == made)["state"] == "loaded"
    assert (
        client.post("/models/test", headers=AUTH, json={"language": "sv"}).json()[
            "tokens_per_second"
        ]
        == 42.0
    )
    assert client.delete(f"/models/{made}", headers=AUTH).status_code == 204
    assert get()["runtime"]["state"] == "unloaded"
    assert path.exists()


def test_model_errors_have_codes(client):
    answer = client.post("/models/qwen3.5-4b/load", json={}, headers=AUTH)
    assert answer.status_code == 409
    assert answer.json()["error"]["code"] == "not_installed"
    assert (
        client.post("/models/nope/download", headers=AUTH).json()["error"]["code"]
        == "unknown_model"
    )
    bad = client.post("/models/qwen3.5-4b/load", json={"context": 5}, headers=AUTH)
    assert bad.status_code == 422


def test_keys_for_live_data_are_never_given_back(client, store):
    listed = client.get("/live", headers=AUTH).json()
    assert {s["name"]: s["needs_key"] for s in listed} == {
        "brave": True, "custom": False, "ecb": False, "eurostat": False, "open_meteo": False,
        "page": False, "searxng": False, "worldbank": False,
    }  # fmt: skip
    wrong = client.put("/live/keys/brave", json={"key": "short"}, headers=AUTH)
    assert wrong.status_code == 422
    assert client.put("/live/keys/ecb", json={"key": "k" * 20}, headers=AUTH).status_code == 404
    spaces = client.put("/live/keys/brave", json={"key": "two words here"}, headers=AUTH)
    assert spaces.json()["error"]["code"] == "bad_key"
    saved = client.put("/live/keys/brave", json={"key": "k" * 20}, headers=AUTH)
    assert saved.status_code == 204
    settings = client.get("/settings", headers=AUTH)
    assert settings.json()["keys_saved"] == ["brave"] and "k" * 20 not in settings.text
    assert client.delete("/live/keys/brave", headers=AUTH).status_code == 204
    assert client.get("/settings", headers=AUTH).json()["keys_saved"] == []


def test_the_search_service_can_be_tested(client):
    refused = client.post("/live/test", headers=AUTH).json()
    assert refused["error"]["code"] == "no_search"
    bad = client.put("/settings", json={"searxng_url": "file:///x"}, headers=AUTH)
    assert bad.json()["error"]["code"] == "bad_address"
    chosen = {"search": "searxng", "searxng_url": "https://searx.example"}
    assert client.put("/settings", json=chosen, headers=AUTH).status_code == 200
    down = client.post("/live/test", headers=AUTH).json()
    assert down["error"]["code"] == "site_unreachable"


def test_a_source_of_the_users_own(client):
    live, key = client.app.state.live, "secret-key-123"
    live._net.pages = {"https://prices.example": '{"now": {"price": "12.5"}, "time": "2026-12-30"}'}
    new = {"name": "Price of oil", "url": "https://prices.example/v1", "key_in": "header",
           "header": "X-Key", "key": key}  # fmt: skip
    values = client.post("/live/custom/look", json=new, headers=AUTH).json()["values"]
    assert values[0] == {"path": ["now", "price"], "value": 12.5}
    assert live._net.sent[0][1]["X-Key"] == key
    missing = client.post("/live/custom", json=new, headers=AUTH).json()
    assert missing["error"]["code"] == "value_missing"
    made = client.post("/live/custom", json=new | {"path": ["now", "price"]}, headers=AUTH)
    assert made.status_code == 201
    settings = client.get("/settings", headers=AUTH)
    assert settings.json()["custom"][0]["name"] == "Price of oil" and key not in settings.text
    assert list(live.keys.saved.values()) == [key]
    # Saving the settings page changes neither the sources nor the keys.
    client.put("/settings", json=settings.json() | {"custom": []}, headers=AUTH)
    assert len(client.get("/settings", headers=AUTH).json()["custom"]) == 1
    gone = client.delete(f"/live/custom/{made.json()['id']}", headers=AUTH)
    assert (gone.status_code, live.keys.saved) == (204, {})


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"url": "https://a.example/?api_key=abc"}, "key_in_address"),
        ({"url": "https://a.example/?q={key}"}, "key_place"),
        ({"url": "https://{key}.example/", "key_in": "address", "key": "k"}, "bad_address"),
        ({"key_in": "header", "header": "Host", "key": "k"}, "bad_header"),
        ({"key_in": "header"}, "key_missing"),
        ({"url": "file:///etc/passwd"}, "bad_address"),
    ],
)
def test_a_source_that_would_show_a_key_or_send_it_wrong_is_refused(client, change, code):
    new = {"name": "Mine", "url": "https://a.example/"} | change
    answer = client.post("/live/custom/look", json=new, headers=AUTH)
    assert answer.json()["error"]["code"] == code
    assert client.app.state.live._net.sent == []
