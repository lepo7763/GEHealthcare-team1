import json
import zipfile
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.umf_rti.analysis import NoUmfRtiDataError, summarize_package
from app.umf_rti.discovery_xml import build_discovery_xml
from tests.test_umf_rti_discovery import _make_db

import pytest


def _package(tmp_path, with_db=True, with_summary=True, with_xml=True, error=None):
    db = tmp_path / "discovery.db"
    _make_db(str(db))
    path = tmp_path / "package.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", "{}")
        if with_summary:
            zf.writestr(
                "umf_rti/summary.json",
                json.dumps(
                    {
                        "domain_id": 13,
                        "duration_seconds": 30,
                        "total_samples": 5,
                        "topic_sample_counts": {"umfreg@13": 5},
                        "recording_files": ["capture.db", "discovery.db"],
                        "warnings": ["Recorder exited early with code 1"],
                    }
                ),
            )
        if with_db:
            zf.write(db, "umf_rti/recording/discovery.db")
        if with_xml:
            zf.writestr("umf_rti/discovery.xml", build_discovery_xml(str(db), 13))
        if error:
            zf.writestr("umf_rti/ERROR.txt", error)
    return str(path)


def test_summary_counts_and_topics(tmp_path):
    s = summarize_package(_package(tmp_path))
    assert s["domain_id"] == 13 and s["duration_seconds"] == 30
    assert s["total_samples"] == 5
    assert s["warnings"] == ["Recorder exited early with code 1"]
    assert s["counts"] == {
        "participants": 1, "writers": 1, "readers": 1, "topics": 1, "topics_with_samples": 1,
    }
    (topic,) = s["topics"]
    assert topic["topic"] == "umfreg"
    assert topic["writers"] == 1 and topic["readers"] == 1
    assert topic["samples"] == 5  # "umfreg@13" matched to "umfreg"
    assert topic["reliability"] == ["RELIABLE"]
    assert topic["durability"] == ["TRANSIENT_LOCAL"]
    assert topic["partitions"] == ["Access"]
    assert s["participants"][0]["service"] == "ROUTING_SERVICE_QOS"
    assert s["has_discovery"] and s["has_discovery_xml"]


def test_summary_without_discovery_db_still_returns_capture_info(tmp_path):
    s = summarize_package(_package(tmp_path, with_db=False, with_xml=False))
    assert s["counts"]["topics"] == 0 and s["topics"] == []
    assert s["total_samples"] == 5
    assert not s["has_discovery"] and not s["has_discovery_xml"]


def test_summary_reports_capture_failure_note(tmp_path):
    s = summarize_package(
        _package(tmp_path, with_db=False, with_summary=False, with_xml=False, error="boom")
    )
    assert s["error"] == "boom"


def test_summary_raises_when_package_has_no_umf_rti(tmp_path):
    path = tmp_path / "p.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", "{}")
    with pytest.raises(NoUmfRtiDataError):
        summarize_package(str(path))


def _client_for(path):
    return patch(
        "app.log_collection.router.packages.get",
        return_value=SimpleNamespace(path=path),
    )


def test_summary_endpoint(tmp_path):
    with _client_for(_package(tmp_path)):
        r = TestClient(app).get("/api/logs/packages/x/umf-rti-summary")
    assert r.status_code == 200
    assert r.json()["topics"][0]["topic"] == "umfreg"


def test_summary_endpoint_404_without_data(tmp_path):
    path = tmp_path / "p.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", "{}")
    with _client_for(str(path)):
        r = TestClient(app).get("/api/logs/packages/x/umf-rti-summary")
    assert r.status_code == 404


def test_summary_endpoint_404_for_unknown_package():
    with patch("app.log_collection.router.packages.get", return_value=None):
        r = TestClient(app).get("/api/logs/packages/x/umf-rti-summary")
    assert r.status_code == 404


def test_discovery_xml_download(tmp_path):
    with _client_for(_package(tmp_path)):
        r = TestClient(app).get("/api/logs/packages/x/umf-rti/discovery.xml")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/xml")
    assert "attachment" in r.headers["content-disposition"]
    assert "<domain_participants>" in r.text


def test_discovery_xml_download_404_when_missing(tmp_path):
    with _client_for(_package(tmp_path, with_xml=False)):
        r = TestClient(app).get("/api/logs/packages/x/umf-rti/discovery.xml")
    assert r.status_code == 404
