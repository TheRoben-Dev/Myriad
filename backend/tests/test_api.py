import pytest
from fastapi.testclient import TestClient

from myriad.api.app import APP_ORIGIN, DEV_ORIGIN, create_app
from myriad.db import Database

TOKEN = "t" * 64
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def client(tmp_path):
    db = Database(tmp_path / "myriad.db")
    db.migrate()
    return TestClient(create_app(db, TOKEN, "127.0.0.1:5000"), base_url="http://127.0.0.1:5000")


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer nope"}, {"Authorization": TOKEN}]
)
@pytest.mark.parametrize("path", ["/health", "/projects", "/missing"])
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
