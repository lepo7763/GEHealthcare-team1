"""Resource-usage panel backend (app/resource_usage)."""

import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.main import app
from app.resource_usage import router as ru_router
from app.resource_usage.collector import (
    NamespaceUsage,
    NodeUsage,
    PodUsage,
    Snapshot,
    component_for,
    namespace_totals,
    parse_summary,
    take_snapshot,
)
from app.resource_usage.sampler import DEFAULT_INTERVAL_S, ResourceSampler

NS = ("iomt-integration",)

SUMMARY = {
    "node": {
        "nodeName": "edge-1",
        "cpu": {"usageNanoCores": 2_000_000_000},
        "memory": {"workingSetBytes": 60 * 2**30},
    },
    "pods": [
        {
            "podRef": {"namespace": "iomt-integration", "name": "iomt-backend-abc"},
            "cpu": {"usageNanoCores": 5_000_000},
            "memory": {"workingSetBytes": 70 * 2**20},
            "network": {"interfaces": [{"rxBytes": 100, "txBytes": 50}, {"rxBytes": 1, "txBytes": 2}]},
            "containers": [{"name": "backend", "cpu": {"usageNanoCores": 5_000_000}, "memory": {"workingSetBytes": 1}}],
        },
        {
            "podRef": {"namespace": "iomt-integration", "name": "umf-rti-capture-x1-zz"},
            "cpu": {"usageNanoCores": 400_000_000},
        },
        {"podRef": {"namespace": "kube-system", "name": "coredns"}, "cpu": {"usageNanoCores": 1}},
    ],
}


def test_parse_summary_keeps_only_watched_namespaces():
    node, pods = parse_summary(SUMMARY, NS, {("iomt-integration", "iomt-backend-abc"): {"app": "iomt-backend"}})
    assert node == {"name": "edge-1", "cpu_cores": 2.0, "memory_bytes": 60 * 2**30}
    assert [p.name for p in pods] == ["iomt-backend-abc", "umf-rti-capture-x1-zz"]
    backend, umf = pods
    assert backend.component == "Backend"
    assert backend.cpu_cores == 0.005
    assert (backend.rx_bytes, backend.tx_bytes) == (101, 52)
    assert backend.containers[0]["name"] == "backend"
    # No labels, no memory reading: falls back to the name prefix and None.
    assert umf.component == "UMF RTI capture"
    assert umf.memory_bytes is None and umf.rx_bytes is None


def test_component_for_unknown_pod_uses_app_label_then_name():
    assert component_for("thing-1", {"app": "custom"}) == "custom"
    assert component_for("thing-1", {}) == "thing-1"
    assert component_for("netshoot-diagnostics-abc", None) == "Netshoot capture"


def test_component_for_collector_jobs():
    # Label set by each collector's Job (`app: <job_prefix>`), or the pod name prefix.
    assert component_for("x", {"app": "core-dump-collector"}) == "Core dump collection"
    assert component_for("firewall-collector-1a2b-xyz", {}) == "Firewall collection"
    assert component_for("prometheus-collector-9f-abc", None) == "Prometheus collection"


class _FakeCore:
    def list_namespaced_pod(self, ns, **_):
        return SimpleNamespace(
            items=[SimpleNamespace(metadata=SimpleNamespace(name="iomt-backend-abc", labels={"app": "iomt-backend"}))]
        )

    def list_node(self, **_):
        return SimpleNamespace(
            items=[
                SimpleNamespace(
                    metadata=SimpleNamespace(name="edge-1"),
                    status=SimpleNamespace(allocatable={"cpu": "20", "memory": "64Gi"}, capacity=None),
                )
            ]
        )

    def connect_get_node_proxy_with_path(self, name, path, **_):
        assert path == "stats/summary"
        return SimpleNamespace(data=json.dumps(SUMMARY).encode())

    def list_namespaced_resource_quota(self, ns, **_):
        q = SimpleNamespace(
            metadata=SimpleNamespace(name="iomt-integration-quota"),
            status=SimpleNamespace(hard={"limits.cpu": "2", "limits.memory": "2Gi"}, used={"limits.cpu": "300m"}),
        )
        return SimpleNamespace(items=[q])


def test_take_snapshot_reads_nodes_pods_and_quota():
    snap = take_snapshot(_FakeCore(), NS)
    assert snap.nodes[0].cpu_capacity_cores == 20.0
    assert snap.nodes[0].memory_capacity_bytes == 64 * 2**30
    assert snap.app_cpu_cores == 0.405
    quota = {q["resource"]: q for q in snap.quota}
    assert quota["limits.cpu"]["used"] == 0.3
    assert quota["limits.memory"] == {
        "namespace": "iomt-integration",
        "quota": "iomt-integration-quota",
        "resource": "limits.memory",
        "hard": 2 * 2**30,
        "used": 0.0,
    }


def _snap(t, pods):
    return Snapshot(
        time=f"2026-12-02T10:00:{t:02d}+00:00",
        nodes=[NodeUsage("edge-1", 2.0, 20.0, 100, 1000)],
        pods=pods,
        quota=[],
    )


def _pod(name, cpu, mem, rx=None, component="UMF RTI capture"):
    return PodUsage("iomt-integration", name, component, cpu, mem, rx, rx)


def test_sampler_keeps_finished_pods_with_avg_and_peak():
    s = ResourceSampler(core_factory=lambda: None)
    s.record(_snap(0, [_pod("job-a", 0.2, 100, rx=1000), _pod("backend", 0.01, 50, component="Backend")]))
    s.record(_snap(5, [_pod("job-a", 0.6, 300, rx=4000), _pod("backend", 0.01, 50, component="Backend")]))
    s.record(_snap(10, [_pod("backend", 0.03, 60, component="Backend")]))  # job-a finished

    r = s.report()
    assert [p["pod"] for p in r["pods"]] == ["backend", "job-a"]  # running first
    job = r["pods"][1]
    assert job["running"] is False and job["cpu_cores_now"] is None
    assert job["cpu_cores_avg"] == 0.4 and job["cpu_cores_peak"] == 0.6
    assert job["memory_bytes_avg"] == 200 and job["memory_bytes_peak"] == 300
    assert job["rx_bytes"] == 3000
    assert job["observed_seconds"] == 5.0

    assert len(r["history"]) == 3
    assert r["peaks"]["app_cpu_cores"] == 0.61
    assert r["app_now"] == {"cpu_cores": 0.03, "memory_bytes": 60, "pods": 1}
    comps = {c["component"]: c for c in r["components"]}
    assert comps["UMF RTI capture"]["cpu_cores_peak"] == 0.6

    s.reset()
    assert s.report()["pods"] == [] and s.report()["history"] == []


def test_sampler_records_errors_and_keeps_going():
    calls = {"n": 0}

    def flaky(core):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("API down")
        return _snap(calls["n"], [])

    s = ResourceSampler(core_factory=lambda: object(), interval_s=0.01, snapshot_fn=flaky)
    s.start()
    import time

    deadline = time.time() + 2
    while calls["n"] < 3 and time.time() < deadline:
        time.sleep(0.01)
    s.stop()
    assert calls["n"] >= 3
    assert len(s.report()["history"]) >= 1


def test_api_endpoints(monkeypatch):
    s = ResourceSampler(core_factory=lambda: None)
    s.start = lambda: None
    s.record(_snap(0, [_pod("job-a", 0.2, 100)]))
    monkeypatch.setattr(ru_router, "get_sampler", lambda: s)
    client = TestClient(app)

    body = client.get("/api/resource-usage").json()
    assert body["pods"][0]["pod"] == "job-a"

    csv_resp = client.get("/api/resource-usage/report.csv")
    assert csv_resp.headers["content-type"].startswith("text/csv")
    lines = csv_resp.text.strip().splitlines()
    assert lines[0].startswith("component,namespace,pod")
    assert "job-a" in lines[1]

    js = client.get("/api/resource-usage/report.json")
    assert "attachment" in js.headers["content-disposition"]

    assert client.post("/api/resource-usage/reset").json() == {"status": "reset"}
    assert client.get("/api/resource-usage").json()["pods"] == []


def test_default_interval_is_two_seconds(monkeypatch):
    # Ethan's request: 5 s could miss short collection Jobs.
    monkeypatch.delenv("RESOURCE_USAGE_INTERVAL_SECONDS", raising=False)
    assert DEFAULT_INTERVAL_S == 2.0


def test_namespace_totals_cover_every_namespace():
    totals = namespace_totals(SUMMARY)
    assert set(totals) == {"iomt-integration", "kube-system"}
    ours = totals["iomt-integration"]
    assert ours.pods == 2
    assert ours.cpu_cores == 0.405
    assert ours.memory_bytes == 70 * 2**20  # the UMF pod has no memory reading
    assert totals["kube-system"].pods == 1


def test_take_snapshot_includes_namespace_breakdown():
    snap = take_snapshot(_FakeCore(), NS)
    assert [t.namespace for t in snap.namespaces] == ["iomt-integration", "kube-system"]  # by memory


def _ns_snap(t, namespaces, node_cpu=2.0, node_mem=1000):
    return Snapshot(
        time=f"2026-12-06T10:00:{t:02d}+00:00",
        nodes=[NodeUsage("edge-1", node_cpu, 20.0, node_mem, 2000)],
        pods=[],
        quota=[],
        namespaces=namespaces,
    )


def test_sampler_reports_namespaces_and_usage_outside_pods():
    s = ResourceSampler(core_factory=lambda: None)
    s.record(_ns_snap(0, [NamespaceUsage("pm", 10, 0.5, 600), NamespaceUsage("iomt-integration", 1, 0.01, 70)]))
    s.record(_ns_snap(2, [NamespaceUsage("pm", 10, 1.5, 400), NamespaceUsage("iomt-integration", 2, 0.03, 90)]))
    s.record(_ns_snap(4, [NamespaceUsage("pm", 10, 1.0, 500)]))  # our Job and backend gone

    r = s.report()
    by_ns = {n["namespace"]: n for n in r["namespaces"]}
    pm = by_ns["pm"]
    assert pm["present"] and not pm["ours"]
    assert pm["cpu_cores_now"] == 1.0 and pm["cpu_cores_peak"] == 1.5 and pm["cpu_cores_avg"] == 1.0
    assert pm["memory_bytes_now"] == 500 and pm["memory_bytes_peak"] == 600
    ours = by_ns["iomt-integration"]
    assert ours["ours"] and not ours["present"]
    assert ours["memory_bytes_now"] is None and ours["memory_bytes_peak"] == 90
    assert [n["namespace"] for n in r["namespaces"]] == ["pm", "iomt-integration"]  # present first, by memory
    # Node 2.0 cores / 1000 B; pods 1.0 cores / 500 B -> the rest is outside pods.
    assert r["outside_pods"] == {"cpu_cores": 1.0, "memory_bytes": 500}

    s.reset()
    # Reset drops the aggregates; the latest reading still describes the node now.
    assert s.report()["namespaces"] == []
    assert s.report()["outside_pods"] == {"cpu_cores": 1.0, "memory_bytes": 500}
