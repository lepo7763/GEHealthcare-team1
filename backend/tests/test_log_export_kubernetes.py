"""Axone export through the Kubernetes API server, with no port-forward.

A local HTTP server stands in for the API server so the real Kubernetes client
(URL building, auth headers, redirects, timeouts) is exercised.
"""

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from kubernetes import client

from app.core import k8s_client
from app.log_export import service
from app.main import app

test_client = TestClient(app)
PROXY = "/api/v1/namespaces/pm/services/axone-log-export-tcp:9200/proxy"
QUERY = {
    "scope": "all",
    "startTimestamp": "2024-01-15T09:00:00.000",
    "endTimestamp": "2024-01-15T09:45:00.000",
    "eventCategory": 3,
}


class FakeApiServer:
    def __init__(self):
        self.requests = []
        self.status, self.body, self.headers, self.delay = 200, b"", {}, 0
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                headers = {name.lower(): value for name, value in self.headers.items()}
                fake.requests.append((self.path, headers))
                time.sleep(fake.delay)
                try:
                    self.send_response(fake.status)
                    for name, value in fake.headers.items():
                        self.send_header(name, value)
                    self.send_header("Content-Length", str(len(fake.body)))
                    self.end_headers()
                    self.wfile.write(fake.body)
                except OSError:
                    pass  # client already timed out

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def point_kubeconfig_at(monkeypatch):
    monkeypatch.delenv("AXONE_LOG_EXPORT_URL", raising=False)
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST", raising=False)

    def point(url):
        configuration = client.Configuration(host=url)
        configuration.api_key["authorization"] = "Bearer test-token"
        monkeypatch.setattr(k8s_client, "_load_config", lambda: None)
        monkeypatch.setattr(
            client.Configuration, "get_default_copy", classmethod(lambda cls: configuration)
        )

    return point


@pytest.fixture
def api_server(point_kubeconfig_at):
    server = FakeApiServer()
    point_kubeconfig_at(server.url)
    yield server
    server.close()


def test_export_goes_through_the_service_proxy_with_kubeconfig_credentials(api_server):
    api_server.body = b"description\r\ncaf\xc3\xa9\r\n"

    response = test_client.get("/api/logs/export", params=QUERY)

    assert response.status_code == 200, response.text
    assert response.content == api_server.body
    ((path, headers),) = api_server.requests
    parsed = urlsplit(path)
    assert parsed.path == f"{PROXY}/getLogsByDateAndEventInCsv"
    assert parse_qs(parsed.query) == {
        "startTimestamp": [QUERY["startTimestamp"]],
        "endTimestamp": [QUERY["endTimestamp"]],
        "eventCategory": ["3"],
    }
    assert headers["authorization"] == "Bearer test-token"
    assert headers["accept"] == "text/csv"


def test_switching_kubeconfig_switches_device(point_kubeconfig_at):
    devices = [FakeApiServer(), FakeApiServer()]
    try:
        for i, device in enumerate(devices):
            device.body = f"device-{i}".encode()
            point_kubeconfig_at(device.url)
            assert test_client.get("/api/logs/export", params=QUERY).content == device.body
        assert [len(d.requests) for d in devices] == [1, 1]
    finally:
        for device in devices:
            device.close()


def test_axone_validation_errors_pass_through(api_server):
    api_server.status, api_server.body = 400, b'["Unrecognized eventCategory"]'

    response = test_client.get("/api/logs/export", params=QUERY)

    assert response.status_code == 400
    assert response.json()["detail"] == "Unrecognized eventCategory"


@pytest.mark.parametrize(
    "upstream,expected,text",
    [
        (401, 503, "credentials"),
        (403, 503, "services/proxy"),
        (404, 503, "pm/axone-log-export-tcp"),
        (503, 503, "pm/axone-log-export-tcp"),
        (500, 502, "could not complete"),
    ],
)
def test_proxy_failures_are_actionable_and_not_retried(api_server, upstream, expected, text):
    api_server.status, api_server.body = upstream, b'{"kind":"Status","message":"internal detail"}'

    response = test_client.get("/api/logs/export", params=QUERY)

    assert response.status_code == expected
    assert text in response.json()["detail"]
    assert "internal detail" not in response.text
    assert len(api_server.requests) == 1


def test_redirects_are_not_followed(api_server):
    elsewhere = FakeApiServer()
    try:
        api_server.status, api_server.headers = 302, {"Location": elsewhere.url}
        response = test_client.get("/api/logs/export", params=QUERY)
    finally:
        elsewhere.close()

    assert response.status_code == 502
    assert elsewhere.requests == []


def test_slow_export_times_out(api_server, monkeypatch):
    monkeypatch.setattr(service, "REQUEST_TIMEOUT_SECONDS", 0.2)
    api_server.delay = 0.6

    response = test_client.get("/api/logs/export", params=QUERY)

    assert response.status_code == 504
    assert len(api_server.requests) == 1


def test_unreachable_device_returns_503(point_kubeconfig_at):
    server = FakeApiServer()
    server.close()
    point_kubeconfig_at(server.url)

    response = test_client.get("/api/logs/export", params=QUERY)

    assert response.status_code == 503
    assert "Kubernetes API" in response.json()["detail"]


def test_missing_kubeconfig_returns_503(point_kubeconfig_at):
    with patch.object(
        k8s_client, "_load_config", side_effect=HTTPException(503, "Missing kubeconfig")
    ):
        response = test_client.get("/api/logs/export", params=QUERY)

    assert response.status_code == 503
    assert response.json()["detail"] == "Missing kubeconfig"
