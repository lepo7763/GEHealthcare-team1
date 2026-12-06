import io
import json
import os
import zipfile
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.core.k8s_client import get_batch_v1_api, get_core_v1_api
from app.main import app

api = TestClient(app)
USER = {"X-IoMT-User-Email": "jane.doe@gehealthcare.com", "X-IoMT-User-Name": "Jane Doe"}


@pytest.fixture
def no_k8s():
    app.dependency_overrides[get_core_v1_api] = lambda: MagicMock()
    app.dependency_overrides[get_batch_v1_api] = lambda: MagicMock()
    yield
    app.dependency_overrides.clear()


def _fake_collect(out=None, **kw):
    target = out or io.BytesIO()
    with zipfile.ZipFile(target, "w") as zf:
        zf.writestr("manifest.json", '{"ok": true}')
    target.seek(0)
    return target


def _log_file():
    return os.path.join(os.environ["IOMT_WORK_DIR"], "audit", "audit_log.json")


def test_login_and_logout_are_written_to_the_json_file():
    user = {"email": "jane.doe@gehealthcare.com", "name": "Jane Doe"}
    assert api.post("/api/audit/login", json=user).status_code == 200
    assert api.post("/api/audit/logout", json=user).status_code == 200

    with open(_log_file(), encoding="utf-8") as f:
        on_disk = json.load(f)
    assert [e["type"] for e in on_disk] == ["login", "logout"]
    assert on_disk[0]["user"] == user and on_disk[0]["timestamp"]

    # API lists newest first and can filter by type.
    assert [e["type"] for e in api.get("/api/audit/events").json()] == ["logout", "login"]
    assert [e["type"] for e in api.get("/api/audit/events?type=login").json()] == ["login"]


def test_login_requires_an_email():
    assert api.post("/api/audit/login", json={"name": "x"}).status_code == 422


def test_collection_records_user_services_params_and_keeps_the_zip(no_k8s, monkeypatch):
    import app.log_collection.router as logs_router

    monkeypatch.setattr(logs_router, "collect_diagnostics", _fake_collect)
    first = api.post(
        "/api/logs/packages?services=container-logs&services=umf-rti"
        "&tail_lines=100&umf_domain_id=12&umf_duration_seconds=30",
        headers=USER,
    ).json()
    # A second run deletes the first package from the package store ...
    api.post("/api/logs/packages?services=container-logs", headers=USER)
    assert api.get(first["url"]).status_code == 404

    events = api.get("/api/audit/events?type=collection").json()
    assert len(events) == 2
    event = events[1]  # oldest = first run
    assert event["user"] == {"email": "jane.doe@gehealthcare.com", "name": "Jane Doe"}
    assert event["services"] == ["container-logs", "umf-rti"]
    assert event["status"] == "success" and event["finished_at"]
    assert event["parameters"]["container-logs"]["tail_lines"] == 100
    assert event["parameters"]["umf-rti"] == {"umf_domain_id": 12, "umf_duration_seconds": 30}
    assert set(event["parameters"]) == {"container-logs", "umf-rti"}
    assert event["package"]["filename"] == first["filename"]

    # ... but the audit copy is still downloadable.
    resp = api.get(event["package"]["url"])
    assert resp.status_code == 200
    assert zipfile.ZipFile(io.BytesIO(resp.content)).read("manifest.json") == b'{"ok": true}'


def test_zip_endpoint_is_audited_and_archived(no_k8s, monkeypatch):
    import app.log_collection.router as logs_router

    monkeypatch.setattr(logs_router, "collect_diagnostics", _fake_collect)
    resp = api.get("/api/logs/zip?services=container-logs", headers=USER)
    assert resp.status_code == 200 and zipfile.is_zipfile(io.BytesIO(resp.content))

    (event,) = api.get("/api/audit/events").json()
    assert event["status"] == "success"
    assert api.get(event["package"]["url"]).content == resp.content


def test_cancelled_and_failed_collections_are_recorded(no_k8s, monkeypatch):
    import app.log_collection.router as logs_router
    from app.diagnostics.service import CollectionCancelledError

    def cancelled(**kw):
        raise CollectionCancelledError("Collection cancelled.")

    monkeypatch.setattr(logs_router, "collect_diagnostics", cancelled)
    assert api.post("/api/logs/packages?services=firewall").status_code == 499

    # CMS without timestamps is rejected before collecting.
    assert api.post("/api/logs/packages?services=cms", headers=USER).status_code == 422

    rejected, cancel = api.get("/api/audit/events").json()
    assert cancel["status"] == "cancelled" and cancel["user"]["email"] == "unknown"
    assert cancel["package"] is None
    assert rejected["status"] == "rejected" and "CMS" in rejected["error"]
    assert rejected["parameters"] == {
        "cms": {"cms_start_datetime": None, "cms_end_datetime": None}
    }


def test_unknown_package_is_404():
    assert api.get("/api/audit/events/" + "0" * 32 + "/package").status_code == 404
    assert api.get("/api/audit/events/../package").status_code == 404
