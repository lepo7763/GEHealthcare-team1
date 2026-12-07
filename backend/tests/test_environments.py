import socket
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from kubernetes import config
from kubernetes.client.exceptions import ApiException

from app.main import app

test_client = TestClient(app)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

SERVICE = "app.environments.service"


def _auth_api(allowed=True, reason=None):
    """Builds a fake AuthorizationV1Api returning a SelfSubjectAccessReview result."""
    api = MagicMock()
    result = MagicMock()
    result.status.allowed = allowed
    result.status.reason = reason
    api.create_self_subject_access_review.return_value = result
    return api


def _patch_kubeconfig():
    """Patches kubeconfig loading so only the mocked auth API is exercised."""
    return (
        patch(f"{SERVICE}.config.load_kube_config"),
        patch(f"{SERVICE}.config.list_kube_config_contexts", return_value=([], None)),
    )


def _patch_auth_api(api):
    return patch(f"{SERVICE}.client.AuthorizationV1Api", return_value=api)


def _post(host="192.168.0.3", port=6443):
    payload = {"host": host}
    if port is not None:
        payload["port"] = port
    return test_client.post("/api/environments/check", json=payload)


# ---------------------------------------------------------------------------
# Reachability
# ---------------------------------------------------------------------------


def test_reachable_platform_reports_success():
    load, contexts = _patch_kubeconfig()
    with patch(f"{SERVICE}.socket.create_connection"), load, contexts, _patch_auth_api(
        _auth_api(True)
    ):
        response = _post()

    assert response.status_code == 200
    body = response.json()
    assert body["reachability"]["ok"] is True
    assert body["reachability"]["status"] == "reachable"
    assert body["reachability"]["latency_ms"] is not None
    assert body["ok"] is True


def test_connection_refused_means_kubernetes_not_running():
    load, contexts = _patch_kubeconfig()
    with patch(
        f"{SERVICE}.socket.create_connection", side_effect=ConnectionRefusedError()
    ), load, contexts, _patch_auth_api(_auth_api(True)):
        response = _post()

    body = response.json()
    assert response.status_code == 200
    assert body["reachability"]["ok"] is False
    assert body["reachability"]["status"] == "connection_refused"
    assert "Kubernetes does not appear to be running" in body["reachability"]["message"]
    assert body["ok"] is False


def test_timeout_reports_unreachable():
    load, contexts = _patch_kubeconfig()
    with patch(
        f"{SERVICE}.socket.create_connection", side_effect=TimeoutError()
    ), load, contexts, _patch_auth_api(_auth_api(True)):
        body = _post().json()

    assert body["reachability"]["status"] == "timeout"
    assert body["reachability"]["ok"] is False


def test_bad_hostname_reports_dns_error():
    load, contexts = _patch_kubeconfig()
    with patch(
        f"{SERVICE}.socket.create_connection",
        side_effect=socket.gaierror("Name or service not known"),
    ), load, contexts, _patch_auth_api(_auth_api(True)):
        body = _post(host="nope.invalid").json()

    assert body["reachability"]["status"] == "dns_error"
    assert "Could not resolve host" in body["reachability"]["message"]


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------


def test_authenticated_credentials_pass():
    load, contexts = _patch_kubeconfig()
    with patch(f"{SERVICE}.socket.create_connection"), load, contexts, _patch_auth_api(
        _auth_api(True)
    ):
        body = _post().json()

    assert body["authentication"]["ok"] is True
    assert body["authentication"]["status"] == "authenticated"
    assert body["authentication"]["allowed"] is True


def test_authenticated_but_denied_still_passes():
    load, contexts = _patch_kubeconfig()
    with patch(f"{SERVICE}.socket.create_connection"), load, contexts, _patch_auth_api(
        _auth_api(allowed=False, reason="limited")
    ):
        body = _post().json()

    # The bar is "just authenticate", so a 200 with allowed=False still proceeds.
    assert body["authentication"]["ok"] is True
    assert body["authentication"]["allowed"] is False
    assert body["ok"] is True


def test_missing_kubeconfig_fails_authentication():
    with patch(f"{SERVICE}.socket.create_connection"), patch(
        f"{SERVICE}.config.load_kube_config",
        side_effect=config.ConfigException("Invalid kube-config file"),
    ):
        body = _post().json()

    assert body["authentication"]["ok"] is False
    assert body["authentication"]["status"] == "no_kubeconfig"
    assert body["ok"] is False


def test_unauthorized_credentials_fail():
    api = MagicMock()
    api.create_self_subject_access_review.side_effect = ApiException(
        status=401, reason="Unauthorized"
    )
    load, contexts = _patch_kubeconfig()
    with patch(f"{SERVICE}.socket.create_connection"), load, contexts, _patch_auth_api(
        api
    ):
        body = _post().json()

    assert body["authentication"]["ok"] is False
    assert body["authentication"]["status"] == "unauthorized"
    assert body["ok"] is False


def test_forbidden_credentials_fail():
    api = MagicMock()
    api.create_self_subject_access_review.side_effect = ApiException(
        status=403, reason="Forbidden"
    )
    load, contexts = _patch_kubeconfig()
    with patch(f"{SERVICE}.socket.create_connection"), load, contexts, _patch_auth_api(
        api
    ):
        body = _post().json()

    assert body["authentication"]["status"] == "forbidden"
    assert body["authentication"]["ok"] is False


def test_unreachable_kubeconfig_cluster_fails():
    api = MagicMock()
    api.create_self_subject_access_review.side_effect = RuntimeError("connection reset")
    load, contexts = _patch_kubeconfig()
    with patch(f"{SERVICE}.socket.create_connection"), load, contexts, _patch_auth_api(
        api
    ):
        body = _post().json()

    assert body["authentication"]["status"] == "cluster_unreachable"
    assert body["authentication"]["ok"] is False


# ---------------------------------------------------------------------------
# Response surfaces kubeconfig identity (so IP/kubeconfig mismatch is visible)
# ---------------------------------------------------------------------------


def test_response_reports_kubeconfig_context_and_server():
    configuration = MagicMock()
    configuration.host = "https://10.0.0.9:6443"
    contexts_value = (
        [
            {
                "name": "portrait-mobile-prod",
                "context": {"cluster": "miniedge", "user": "diagnostic-ops"},
            }
        ],
        {
            "name": "portrait-mobile-prod",
            "context": {"cluster": "miniedge", "user": "diagnostic-ops"},
        },
    )
    with patch(f"{SERVICE}.socket.create_connection"), patch(
        f"{SERVICE}.config.load_kube_config"
    ), patch(
        f"{SERVICE}.config.list_kube_config_contexts", return_value=contexts_value
    ), patch(
        f"{SERVICE}.client.Configuration", return_value=configuration
    ), patch(
        f"{SERVICE}.client.ApiClient"
    ), _patch_auth_api(
        _auth_api(True)
    ):
        body = _post().json()

    auth = body["authentication"]
    assert auth["context"] == "portrait-mobile-prod"
    assert auth["server"] == "https://10.0.0.9:6443"
    assert auth["user"] == "diagnostic-ops"


# ---------------------------------------------------------------------------
# Request validation
# ---------------------------------------------------------------------------


def test_missing_host_returns_422():
    assert test_client.post("/api/environments/check", json={}).status_code == 422


def test_blank_host_returns_422():
    assert _post(host="   ").status_code == 422


def test_invalid_port_returns_422():
    assert _post(port=0).status_code == 422
    assert _post(port=70000).status_code == 422


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

DISCOVERY = "app.environments.discovery"


def _discover(body, sweep, arp=None, peers=None, locals_=("192.168.0.9",), gateway=None, nodes=()):
    load, contexts = _patch_kubeconfig()
    with patch(f"{SERVICE}.socket.create_connection"), load, contexts, _patch_auth_api(
        _auth_api(True)
    ), patch(f"{DISCOVERY}.sweep_subnet", return_value=sweep), patch(
        f"{DISCOVERY}.arp_neighbours", return_value=arp or {}
    ), patch(f"{DISCOVERY}.default_gateway", return_value=gateway), patch(
        f"{DISCOVERY}.local_ipv4_addresses", return_value=list(locals_)
    ), patch(f"{DISCOVERY}.connected_peers", return_value=peers or {}), patch(
        f"{DISCOVERY}.client.VersionApi"
    ) as ver, patch(f"{DISCOVERY}.client.CoreV1Api") as core:
        ver.return_value.get_code.return_value.git_version = "v1.29.0"
        core.return_value.list_node.return_value.items = list(nodes)
        core.return_value.list_namespace.return_value.items = []
        return test_client.post("/api/environments/discover", json=body)


def test_discover_finds_devices_from_the_pcs_own_network():
    response = _discover(
        {"host": "192.168.0.3"},
        sweep={"192.168.0.6": [3389]},
        arp={"192.168.0.1": "aa:bb:cc:dd:ee:ff", "192.168.0.7": "11:22:33:44:55:66"},
        gateway="192.168.0.1",
    )

    assert response.status_code == 200
    body = response.json()
    roles = {d["ip"]: d["role"] for d in body["devices"]}
    assert roles["192.168.0.1"] == "gateway"
    assert roles["192.168.0.3"] == "platform"
    assert roles["192.168.0.6"] == "workstation"
    assert roles["192.168.0.9"] == "workstation"  # this PC
    assert roles["192.168.0.7"] == "device"  # found only through ARP
    assert body["network"]["subnet"] == "192.168.0.0/24"


def test_discover_without_host_picks_the_device_answering_on_6443():
    response = _discover(
        {},
        sweep={"192.168.0.3": [6443, 22], "192.168.0.5": [3389]},
        peers={"192.168.0.3": [22]},
    )

    body = response.json()
    assert body["host"] == "192.168.0.3"
    assert body["settings"]["kubernetes_api"] == "192.168.0.3:6443"
    by_ip = {d["ip"]: d for d in body["devices"]}
    assert by_ip["192.168.0.3"]["role"] == "platform"
    assert by_ip["192.168.0.3"]["details"] == "Connected to this PC on port 22"


def test_discover_without_host_and_no_kubernetes_reports_not_found():
    response = _discover({}, sweep={"192.168.0.5": [3389]})

    body = response.json()
    assert body["ok"] is False
    assert body["host"] == ""
    assert body["reachability"]["status"] == "not_found"
    assert len(body["devices"]) >= 1


def test_discover_skips_sweep_on_public_address_and_without_local_network():
    load, contexts = _patch_kubeconfig()
    with patch(
        f"{SERVICE}.socket.create_connection", side_effect=TimeoutError()
    ), load, contexts, _patch_auth_api(_auth_api(False)), patch(
        f"{DISCOVERY}.sweep_subnet"
    ) as sweep, patch(f"{DISCOVERY}.local_ipv4_addresses", return_value=[]), patch(
        f"{DISCOVERY}.connected_peers", return_value={}
    ), patch(f"{DISCOVERY}.default_gateway", return_value=None):
        response = test_client.post(
            "/api/environments/discover", json={"host": "8.8.8.8"}
        )

    sweep.assert_not_called()
    assert response.json()["devices"] == []
    assert response.json()["ok"] is False
