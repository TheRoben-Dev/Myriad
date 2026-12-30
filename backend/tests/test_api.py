import pytest
from conftest import wait_for, write_gguf
from fastapi.testclient import TestClient

from myriad.api.app import APP_ORIGIN, DEV_ORIGIN, create_app
from myriad.db.files import FileStore
from myriad.db.plans import PlanStore
from myriad.files.shelf import Shelf
from myriad.inference.llama import LlamaBackend
from myriad.inference.runtime import Runtime
from myriad.models.catalog import load_catalog
from myriad.models.library import Library
from myriad.planning.planner import Planner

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
    app = create_app(
        store.db,
        TOKEN,
        "127.0.0.1:5000",
        library,
        runtime,
        Planner(PlanStore(store.db), runtime, shelf),
        shelf,
    )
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
