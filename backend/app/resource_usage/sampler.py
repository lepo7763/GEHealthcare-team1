"""Background sampler: polls the kubelet every few seconds and keeps a rolling history.

Collection Jobs (Netshoot, UMF RTI) live for seconds to minutes and are deleted
when they finish, so a single reading would usually miss them. The sampler keeps
per-pod running aggregates (avg / peak CPU and memory, network bytes) that stay
after the pod is gone, which is what we hand over to GE as "resource use while
the app is running".
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Callable, Optional

from app.resource_usage.collector import Snapshot, take_snapshot, watched_namespaces

log = logging.getLogger(__name__)

# 2 s so short collection Jobs are caught. The kubelet itself refreshes pod
# stats roughly every 10 s, so consecutive samples can repeat a reading; the
# shorter interval mainly means a Job is seen as soon as its first stats exist.
DEFAULT_INTERVAL_S = float(os.environ.get("RESOURCE_USAGE_INTERVAL_SECONDS", "2"))
HISTORY_POINTS = int(os.environ.get("RESOURCE_USAGE_HISTORY_POINTS", "1800"))  # 1 h at 2 s
MAX_PODS = 200


class _PodAgg:
    def __init__(self, namespace: str, name: str, component: str, now: str) -> None:
        self.namespace = namespace
        self.name = name
        self.component = component
        self.first_seen = now
        self.last_seen = now
        self.samples = 0
        self.cpu_sum = 0.0
        self.cpu_peak = 0.0
        self.mem_sum = 0
        self.mem_peak = 0
        self.rx_first: Optional[int] = None
        self.tx_first: Optional[int] = None
        self.rx_last: Optional[int] = None
        self.tx_last: Optional[int] = None
        self.cpu_now: Optional[float] = None
        self.mem_now: Optional[int] = None

    def add(self, pod, now: str) -> None:
        self.last_seen = now
        self.samples += 1
        cpu = pod.cpu_cores or 0.0
        mem = pod.memory_bytes or 0
        self.cpu_sum += cpu
        self.mem_sum += mem
        self.cpu_peak = max(self.cpu_peak, cpu)
        self.mem_peak = max(self.mem_peak, mem)
        self.cpu_now, self.mem_now = pod.cpu_cores, pod.memory_bytes
        if pod.rx_bytes is not None:
            self.rx_first = pod.rx_bytes if self.rx_first is None else self.rx_first
            self.rx_last = pod.rx_bytes
        if pod.tx_bytes is not None:
            self.tx_first = pod.tx_bytes if self.tx_first is None else self.tx_first
            self.tx_last = pod.tx_bytes

    def to_dict(self, running: bool) -> dict:
        n = self.samples or 1
        start = datetime.fromisoformat(self.first_seen)
        end = datetime.fromisoformat(self.last_seen)
        return {
            "namespace": self.namespace,
            "pod": self.name,
            "component": self.component,
            "running": running,
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "observed_seconds": round((end - start).total_seconds(), 1),
            "samples": self.samples,
            "cpu_cores_now": self.cpu_now if running else None,
            "cpu_cores_avg": round(self.cpu_sum / n, 4),
            "cpu_cores_peak": round(self.cpu_peak, 4),
            "memory_bytes_now": self.mem_now if running else None,
            "memory_bytes_avg": int(self.mem_sum / n),
            "memory_bytes_peak": self.mem_peak,
            # Counters are cumulative since the pod started; the delta is what
            # moved while we watched.
            "rx_bytes": None if self.rx_last is None else self.rx_last - self.rx_first,
            "tx_bytes": None if self.tx_last is None else self.tx_last - self.tx_first,
        }


class _NamespaceAgg:
    """Running totals for one namespace, summed over its pods at each sample."""

    def __init__(self, namespace: str) -> None:
        self.namespace = namespace
        self.samples = 0
        self.cpu_sum = 0.0
        self.cpu_peak = 0.0
        self.mem_sum = 0
        self.mem_peak = 0
        self.pods_now = 0
        self.cpu_now = 0.0
        self.mem_now = 0

    def add(self, usage) -> None:
        self.samples += 1
        self.cpu_sum += usage.cpu_cores
        self.mem_sum += usage.memory_bytes
        self.cpu_peak = max(self.cpu_peak, usage.cpu_cores)
        self.mem_peak = max(self.mem_peak, usage.memory_bytes)
        self.pods_now = usage.pods
        self.cpu_now = usage.cpu_cores
        self.mem_now = usage.memory_bytes

    def to_dict(self, present: bool, ours: bool) -> dict:
        n = self.samples or 1
        return {
            "namespace": self.namespace,
            "ours": ours,
            "present": present,
            "pods": self.pods_now if present else 0,
            "cpu_cores_now": round(self.cpu_now, 4) if present else None,
            "cpu_cores_avg": round(self.cpu_sum / n, 4),
            "cpu_cores_peak": round(self.cpu_peak, 4),
            "memory_bytes_now": self.mem_now if present else None,
            "memory_bytes_avg": int(self.mem_sum / n),
            "memory_bytes_peak": self.mem_peak,
        }


class ResourceSampler:
    def __init__(
        self,
        core_factory: Callable,
        interval_s: float = DEFAULT_INTERVAL_S,
        history_points: int = HISTORY_POINTS,
        snapshot_fn: Callable = take_snapshot,
    ) -> None:
        self._core_factory = core_factory
        self._snapshot_fn = snapshot_fn
        self.interval_s = interval_s
        self._lock = threading.Lock()
        self._history: deque = deque(maxlen=history_points)
        self._pods: dict[tuple[str, str], _PodAgg] = {}
        self._running_keys: set[tuple[str, str]] = set()
        self._namespaces: dict[str, _NamespaceAgg] = {}
        self._present_ns: set[str] = set()
        self._latest: Optional[Snapshot] = None
        self._last_error: Optional[str] = None
        self._started_at: Optional[str] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    # -- lifecycle -----------------------------------------------------------
    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._started_at = datetime.now(timezone.utc).isoformat()
            self._thread = threading.Thread(target=self._loop, name="resource-usage", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _loop(self) -> None:
        core = None
        while not self._stop.is_set():
            began = time.monotonic()
            try:
                core = core or self._core_factory()
                self.record(self._snapshot_fn(core))
            except Exception as exc:  # keep sampling through API blips (k3s restarts)
                core = None
                with self._lock:
                    self._last_error = f"{type(exc).__name__}: {str(exc)[:200]}"
                log.warning("resource usage sample failed: %s", exc)
            self._stop.wait(max(0.5, self.interval_s - (time.monotonic() - began)))

    # -- data ----------------------------------------------------------------
    def record(self, snap: Snapshot) -> None:
        with self._lock:
            self._latest = snap
            self._last_error = None
            node_cpu = sum(n.cpu_cores or 0 for n in snap.nodes)
            node_mem = sum(n.memory_bytes or 0 for n in snap.nodes)
            self._history.append(
                {
                    "time": snap.time,
                    "node_cpu_cores": round(node_cpu, 4),
                    "node_memory_bytes": node_mem,
                    "app_cpu_cores": round(snap.app_cpu_cores, 4),
                    "app_memory_bytes": snap.app_memory_bytes,
                    "app_pods": len(snap.pods),
                }
            )
            running = set()
            for pod in snap.pods:
                key = (pod.namespace, pod.name)
                running.add(key)
                agg = self._pods.get(key)
                if agg is None:
                    agg = self._pods[key] = _PodAgg(pod.namespace, pod.name, pod.component, snap.time)
                agg.add(pod, snap.time)
            self._running_keys = running
            self._present_ns = set()
            for usage in snap.namespaces:
                self._present_ns.add(usage.namespace)
                self._namespaces.setdefault(usage.namespace, _NamespaceAgg(usage.namespace)).add(usage)
            if len(self._pods) > MAX_PODS:
                finished = sorted(
                    (a for k, a in self._pods.items() if k not in running), key=lambda a: a.last_seen
                )
                for a in finished[: len(self._pods) - MAX_PODS]:
                    del self._pods[(a.namespace, a.name)]

    def reset(self) -> None:
        with self._lock:
            self._history.clear()
            self._pods.clear()
            self._running_keys = set()
            self._namespaces.clear()
            self._present_ns = set()
            self._started_at = datetime.now(timezone.utc).isoformat()

    def report(self) -> dict:
        with self._lock:
            snap = self._latest
            pods = [a.to_dict((a.namespace, a.name) in self._running_keys) for a in self._pods.values()]
            pods.sort(key=lambda p: (not p["running"], p["last_seen"]), reverse=False)
            pods = [p for p in pods if p["running"]] + sorted(
                (p for p in pods if not p["running"]), key=lambda p: p["last_seen"], reverse=True
            )
            history = list(self._history)
            components: dict[str, dict] = {}
            for p in pods:
                c = components.setdefault(
                    p["component"],
                    {"component": p["component"], "pods": 0, "cpu_cores_peak": 0.0, "memory_bytes_peak": 0},
                )
                c["pods"] += 1
                c["cpu_cores_peak"] = max(c["cpu_cores_peak"], p["cpu_cores_peak"])
                c["memory_bytes_peak"] = max(c["memory_bytes_peak"], p["memory_bytes_peak"])
            peaks = {
                "app_cpu_cores": max((h["app_cpu_cores"] for h in history), default=None),
                "app_memory_bytes": max((h["app_memory_bytes"] for h in history), default=None),
                "node_cpu_cores": max((h["node_cpu_cores"] for h in history), default=None),
                "node_memory_bytes": max((h["node_memory_bytes"] for h in history), default=None),
            }
            ours = set(watched_namespaces())
            namespaces = sorted(
                (a.to_dict(a.namespace in self._present_ns, a.namespace in ours) for a in self._namespaces.values()),
                key=lambda d: (d["memory_bytes_now"] or 0, d["memory_bytes_peak"]),
                reverse=True,
            )
            # What the node uses outside every pod: k3s itself, the OS, system
            # services, kernel memory. Often the biggest line on the MiniEdge.
            outside_pods = None
            if snap and snap.nodes and snap.namespaces:
                pods_cpu = sum(t.cpu_cores for t in snap.namespaces)
                pods_mem = sum(t.memory_bytes for t in snap.namespaces)
                node_cpu = sum(n.cpu_cores or 0 for n in snap.nodes)
                node_mem = sum(n.memory_bytes or 0 for n in snap.nodes)
                outside_pods = {
                    "cpu_cores": round(max(node_cpu - pods_cpu, 0.0), 4),
                    "memory_bytes": max(node_mem - pods_mem, 0),
                }
            return {
                "sampler": {
                    "running": self.running,
                    "interval_seconds": self.interval_s,
                    "started_at": self._started_at,
                    "last_sample": snap.time if snap else None,
                    "last_error": self._last_error,
                    "namespaces": list(watched_namespaces()),
                    "source": "kubelet Summary API (/api/v1/nodes/<node>/proxy/stats/summary)",
                },
                "nodes": [
                    {
                        "name": n.name,
                        "cpu_cores": n.cpu_cores,
                        "cpu_capacity_cores": n.cpu_capacity_cores,
                        "memory_bytes": n.memory_bytes,
                        "memory_capacity_bytes": n.memory_capacity_bytes,
                    }
                    for n in (snap.nodes if snap else [])
                ],
                "app_now": {
                    "cpu_cores": snap.app_cpu_cores if snap else None,
                    "memory_bytes": snap.app_memory_bytes if snap else None,
                    "pods": len(snap.pods) if snap else 0,
                },
                "peaks": peaks,
                "quota": snap.quota if snap else [],
                "components": sorted(components.values(), key=lambda c: c["component"]),
                "pods": pods,
                "namespaces": namespaces,
                "outside_pods": outside_pods,
                "history": history,
            }


_sampler: Optional[ResourceSampler] = None


def get_sampler() -> ResourceSampler:
    global _sampler
    if _sampler is None:
        from app.core.k8s_client import get_core_v1_api

        _sampler = ResourceSampler(core_factory=get_core_v1_api)
    return _sampler
