"""Read CPU / memory / network usage from the kubelet.

metrics-server is not reliable on the MiniEdge (the metrics.k8s.io API answers
503), so we read the kubelet's Summary API through the API server's node proxy
(`/api/v1/nodes/<node>/proxy/stats/summary`). It has the node totals and every
pod's usage, which is all the resource-usage panel needs.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from kubernetes.utils.quantity import parse_quantity

DEFAULT_NAMESPACES = ("iomt-integration",)

# Pod label `app` -> component shown in the panel.
_COMPONENTS = {
    "iomt-backend": "Backend",
    "netshoot-diagnostics": "Netshoot capture",
    "umf-rti-capture": "UMF RTI capture",
    "core-dump-collector": "Core dump collection",
    "firewall-collector": "Firewall collection",
    "prometheus-collector": "Prometheus collection",
}


def watched_namespaces() -> tuple[str, ...]:
    """Namespaces whose pods count as "our app" (RESOURCE_USAGE_NAMESPACES, comma-separated)."""
    raw = os.environ.get("RESOURCE_USAGE_NAMESPACES", "")
    names = tuple(n.strip() for n in raw.split(",") if n.strip())
    return names or DEFAULT_NAMESPACES


def component_for(name: str, labels: Optional[dict]) -> str:
    app = (labels or {}).get("app")
    if app in _COMPONENTS:
        return _COMPONENTS[app]
    for prefix, label in _COMPONENTS.items():
        if name.startswith(prefix):
            return label
    return app or name


@dataclass
class PodUsage:
    namespace: str
    name: str
    component: str
    cpu_cores: Optional[float]
    memory_bytes: Optional[int]
    rx_bytes: Optional[int] = None
    tx_bytes: Optional[int] = None
    containers: list[dict] = field(default_factory=list)


@dataclass
class NodeUsage:
    name: str
    cpu_cores: Optional[float]
    cpu_capacity_cores: Optional[float]
    memory_bytes: Optional[int]
    memory_capacity_bytes: Optional[int]


@dataclass
class NamespaceUsage:
    namespace: str
    pods: int
    cpu_cores: float
    memory_bytes: int


@dataclass
class Snapshot:
    time: str
    nodes: list[NodeUsage]
    pods: list[PodUsage]  # only pods in the watched namespaces
    quota: list[dict]
    # Every namespace on the node(s), so the panel can show who else uses the box.
    namespaces: list[NamespaceUsage] = field(default_factory=list)

    @property
    def app_cpu_cores(self) -> float:
        return sum(p.cpu_cores or 0.0 for p in self.pods)

    @property
    def app_memory_bytes(self) -> int:
        return sum(p.memory_bytes or 0 for p in self.pods)


def _cores(cpu: Optional[dict]) -> Optional[float]:
    nano = (cpu or {}).get("usageNanoCores")
    return None if nano is None else nano / 1e9


def _working_set(mem: Optional[dict]) -> Optional[int]:
    return (mem or {}).get("workingSetBytes")


def _network(net: Optional[dict]) -> tuple[Optional[int], Optional[int]]:
    if not net:
        return None, None
    ifaces = net.get("interfaces") or [net]
    rx = sum(i.get("rxBytes") or 0 for i in ifaces)
    tx = sum(i.get("txBytes") or 0 for i in ifaces)
    return rx, tx


def parse_summary(summary: dict, namespaces: tuple[str, ...], pod_labels: dict) -> tuple[dict, list[PodUsage]]:
    """Split one kubelet Summary into node totals and our app's pods."""
    node = summary.get("node") or {}
    node_part = {
        "name": node.get("nodeName"),
        "cpu_cores": _cores(node.get("cpu")),
        "memory_bytes": _working_set(node.get("memory")),
    }
    pods = []
    for pod in summary.get("pods") or []:
        ref = pod.get("podRef") or {}
        ns, name = ref.get("namespace"), ref.get("name")
        if ns not in namespaces or not name:
            continue
        rx, tx = _network(pod.get("network"))
        pods.append(
            PodUsage(
                namespace=ns,
                name=name,
                component=component_for(name, pod_labels.get((ns, name))),
                cpu_cores=_cores(pod.get("cpu")),
                memory_bytes=_working_set(pod.get("memory")),
                rx_bytes=rx,
                tx_bytes=tx,
                containers=[
                    {
                        "name": c.get("name"),
                        "cpu_cores": _cores(c.get("cpu")),
                        "memory_bytes": _working_set(c.get("memory")),
                    }
                    for c in pod.get("containers") or []
                ],
            )
        )
    return node_part, pods


def namespace_totals(summary: dict) -> dict[str, NamespaceUsage]:
    """CPU / memory per namespace across all pods in one kubelet Summary."""
    totals: dict[str, NamespaceUsage] = {}
    for pod in summary.get("pods") or []:
        ns = (pod.get("podRef") or {}).get("namespace")
        if not ns:
            continue
        t = totals.setdefault(ns, NamespaceUsage(ns, 0, 0.0, 0))
        t.pods += 1
        t.cpu_cores += _cores(pod.get("cpu")) or 0.0
        t.memory_bytes += _working_set(pod.get("memory")) or 0
    return totals


def _quantity(value) -> Optional[float]:
    try:
        return float(parse_quantity(value))
    except (ValueError, TypeError):
        return None


def read_quota(core, namespace: str) -> list[dict]:
    out = []
    for q in core.list_namespaced_resource_quota(namespace, _request_timeout=10).items:
        hard = q.status.hard or {}
        used = q.status.used or {}
        for key in sorted(hard):
            out.append(
                {
                    "namespace": namespace,
                    "quota": q.metadata.name,
                    "resource": key,
                    "hard": _quantity(hard[key]),
                    "used": _quantity(used.get(key, 0)),
                }
            )
    return out


def take_snapshot(core, namespaces: Optional[tuple[str, ...]] = None) -> Snapshot:
    """One reading of every node plus the pods in `namespaces`."""
    namespaces = namespaces or watched_namespaces()
    labels = {}
    for ns in namespaces:
        for p in core.list_namespaced_pod(ns, _request_timeout=10).items:
            labels[(ns, p.metadata.name)] = p.metadata.labels or {}

    nodes, pods = [], []
    ns_totals: dict[str, NamespaceUsage] = {}
    for n in core.list_node(_request_timeout=10).items:
        raw = core.connect_get_node_proxy_with_path(
            n.metadata.name, "stats/summary", _preload_content=False, _request_timeout=10
        )
        summary = json.loads(raw.data)
        node_part, node_pods = parse_summary(summary, namespaces, labels)
        for ns, t in namespace_totals(summary).items():
            acc = ns_totals.setdefault(ns, NamespaceUsage(ns, 0, 0.0, 0))
            acc.pods += t.pods
            acc.cpu_cores += t.cpu_cores
            acc.memory_bytes += t.memory_bytes
        cap = n.status.allocatable or n.status.capacity or {}
        nodes.append(
            NodeUsage(
                name=node_part["name"] or n.metadata.name,
                cpu_cores=node_part["cpu_cores"],
                cpu_capacity_cores=_quantity(cap.get("cpu")),
                memory_bytes=node_part["memory_bytes"],
                memory_capacity_bytes=_quantity(cap.get("memory")),
            )
        )
        pods.extend(node_pods)

    quota = []
    for ns in namespaces:
        quota.extend(read_quota(core, ns))

    return Snapshot(
        time=datetime.now(timezone.utc).isoformat(),
        nodes=nodes,
        pods=pods,
        quota=quota,
        namespaces=sorted(ns_totals.values(), key=lambda t: t.memory_bytes, reverse=True),
    )
