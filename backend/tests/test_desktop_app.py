"""The optional same-origin frontend mount used by the desktop app.

Without IOMT_FRONTEND_DIR the API behaves exactly as before (no page at /). With it
set, the built React UI is served from / without shadowing any API route.
"""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture(autouse=True)
def no_frontend_env(monkeypatch):
    # The battery may be run in a shell where the desktop app exported this.
    monkeypatch.delenv("IOMT_FRONTEND_DIR", raising=False)


@pytest.fixture
def built_frontend(tmp_path):
    (tmp_path / "index.html").write_text(
        "<!doctype html><html><body><div id=\"root\">built-ui</div></body></html>"
    )
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "app.js").write_text("console.log('built-ui');")
    return tmp_path


def test_root_is_not_served_without_a_built_frontend():
    client = TestClient(create_app())

    assert client.get("/").status_code == 404
    assert client.get("/api/health").status_code == 200


def test_built_frontend_is_served_at_root(built_frontend):
    client = TestClient(create_app(str(built_frontend)))

    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "built-ui" in response.text


def test_built_frontend_assets_are_served(built_frontend):
    client = TestClient(create_app(str(built_frontend)))

    response = client.get("/assets/app.js")

    assert response.status_code == 200
    assert "built-ui" in response.text


def test_frontend_dir_can_come_from_the_environment(built_frontend, monkeypatch):
    monkeypatch.setenv("IOMT_FRONTEND_DIR", str(built_frontend))

    client = TestClient(create_app())

    assert client.get("/").status_code == 200


def test_api_routes_still_win_over_the_frontend_mount(built_frontend):
    client = TestClient(create_app(str(built_frontend)))

    health = client.get("/api/health")
    openapi = client.get("/openapi.json")

    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert openapi.status_code == 200
    assert openapi.json()["info"]["title"] == "IoMT Analysis Tool"


def test_analysis_page_is_still_served_with_the_frontend_mounted(built_frontend):
    client = TestClient(create_app(str(built_frontend)))

    response = client.get("/analysis/")

    assert response.status_code == 200
    assert "built-ui" not in response.text


def test_missing_index_html_fails_fast(tmp_path):
    with pytest.raises(RuntimeError, match="has no index.html"):
        create_app(str(tmp_path))
