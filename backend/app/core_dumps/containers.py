"""Collect /var/corefiles from the application containers themselves.

Each running container is checked over exec; those that have the directory are
listed and their files streamed out the same way. This needs ``pods/exec`` in
every namespace (kubernetes/core-dump-rbac.yaml) and ``sh``, ``find``,
``stat``, ``sha256sum`` and ``cat`` in the container.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import BinaryIO, Callable, List, Optional, Tuple

from kubernetes import client

from app.core.job_exec import SMALL_OUTPUT_LIMIT, JobExecError, exec_to_sink
from app.log_collection.progress import tracker

from .collector import CoreDumpCollectionError, HashingSink, parse_sha256
from .config import CoreDumpConfig
from .parsing import CONTAINER_SOURCE, TREE_SCRIPT, is_safe_relative_path, parse_tree
from .schemas import ContainerScan, CoreDumpFile

_PRESENT = "PRESENT"
_ABSENT = "ABSENT"
_PROBE_SCRIPT = (
    f'if [ ! -d "$1" ]; then echo {_ABSENT}; exit 0; fi\n'
    f'cd "$1" || exit 1\necho {_PRESENT}{TREE_SCRIPT}'
)
# How the container runtimes word "this image has no sh".
_NO_SHELL_MARKERS = ("executable file not found", "sh: no such file or directory")


@dataclass
class ContainerFindings:
    scans: List[ContainerScan] = field(default_factory=list)
    files: List[CoreDumpFile] = field(default_factory=list)


def _containers_of(pod: client.V1Pod) -> List[Tuple[str, bool]]:
    """(name, is_running) for the pod's containers.

    Init containers count only while running (i.e. native sidecars).
    """
    status = pod.status
    running = {
        s.name
        for statuses in (
            (status.container_statuses, status.init_container_statuses)
            if status
            else ()
        )
        for s in statuses or []
        if s.state and s.state.running
    }
    spec = pod.spec
    names = [(c.name, c.name in running) for c in (spec.containers or [])]
    names += [(c.name, True) for c in (spec.init_containers or []) if c.name in running]
    return names


def _is_own_collector(pod: client.V1Pod, config: CoreDumpConfig) -> bool:
    """True for this tool's collector Job pods, which can vanish mid-scan."""
    labels = pod.metadata.labels or {}
    return (
        pod.metadata.namespace == config.namespace
        and labels.get("app") == config.job_prefix
    )


class ContainerSource:
    """File operations inside application containers.

    Offers the same ``remote_sha256``/``fetch_file`` as CollectorSession.
    """

    def __init__(self, core: client.CoreV1Api, config: CoreDumpConfig) -> None:
        self.core = core
        self.config = config

    def _exec(
        self,
        namespace: str,
        pod: str,
        container: str,
        command: List[str],
        sink: BinaryIO,
        timeout_seconds: float,
        on_bytes: Optional[Callable[[int], None]] = None,
        limit_bytes: Optional[int] = None,
    ) -> None:
        try:
            exec_to_sink(
                self.core,
                pod,
                namespace,
                container,
                command,
                sink,
                timeout_seconds,
                on_bytes=on_bytes,
                limit_bytes=limit_bytes,
            )
        except JobExecError as e:
            raise CoreDumpCollectionError(str(e)) from e

    def _exec_text(
        self,
        namespace: str,
        pod: str,
        container: str,
        command: List[str],
        timeout_seconds: float,
    ) -> str:
        buffer = io.BytesIO()
        self._exec(
            namespace, pod, container, command, buffer, timeout_seconds,
            limit_bytes=SMALL_OUTPUT_LIMIT,
        )
        return buffer.getvalue().decode("utf-8", "replace")

    def _in_core_dir(self, script: str, path: str) -> List[str]:
        if not is_safe_relative_path(path):
            raise CoreDumpCollectionError(f"Refusing unsafe path: {path!r}")
        return ["sh", "-c", f'cd "$1" && {script}', "sh", self.config.container_dir, path]

    def probe(
        self, namespace: str, pod: str, container: str
    ) -> Tuple[ContainerScan, List[CoreDumpFile]]:
        """Check one container; problems are reported in the scan, not raised."""
        scan = ContainerScan(
            namespace=namespace, pod=pod, container=container, status="error"
        )
        try:
            output = self._exec_text(
                namespace,
                pod,
                container,
                ["sh", "-c", _PROBE_SCRIPT, "sh", self.config.container_dir],
                self.config.container_probe_timeout_seconds,
            )
        except CoreDumpCollectionError as e:
            scan.error = str(e)
            if any(marker in scan.error for marker in _NO_SHELL_MARKERS):
                scan.status = "no_shell"
            return scan, []
        marker, _, listing_text = output.partition("\n")
        if marker.strip() == _ABSENT:
            scan.status = "absent"
            return scan, []
        if marker.strip() != _PRESENT:
            scan.error = "Unexpected output while checking for core files."
            return scan, []
        listing = parse_tree(listing_text, CONTAINER_SOURCE)
        files = [
            f.model_copy(
                update={"namespace": namespace, "pod": pod, "container": container}
            )
            for f in listing.files
        ]
        scan.status = "found"
        scan.file_count = len(files)
        scan.skipped_symlinks = listing.symlinks
        scan.error = "; ".join(listing.errors) or None
        return scan, files

    def scan(
        self, on_container: Optional[Callable[[str], None]] = None
    ) -> ContainerFindings:
        """Check every container in the cluster for the core directory."""
        try:
            pods = self.core.list_pod_for_all_namespaces(
                watch=False, _request_timeout=10
            ).items
        except Exception as e:
            raise CoreDumpCollectionError(f"Could not list pods: {e}") from e

        findings = ContainerFindings()
        for pod in pods:
            if _is_own_collector(pod, self.config):
                continue
            namespace, pod_name = pod.metadata.namespace, pod.metadata.name
            for container, is_running in _containers_of(pod):
                tracker.check_cancelled()
                if not is_running:
                    findings.scans.append(
                        ContainerScan(
                            namespace=namespace,
                            pod=pod_name,
                            container=container,
                            status="not_running",
                        )
                    )
                    continue
                if on_container:
                    on_container(f"{namespace}/{pod_name}/{container}")
                scan, files = self.probe(namespace, pod_name, container)
                findings.scans.append(scan)
                findings.files.extend(files)
        return findings

    def remote_sha256(self, f: CoreDumpFile) -> str:
        output = self._exec_text(
            f.namespace,
            f.pod,
            f.container,
            self._in_core_dir('sha256sum "./$2"', f.path),
            self.config.transfer_timeout_seconds,
        )
        return parse_sha256(output, f.path, CoreDumpCollectionError)

    def fetch_file(
        self,
        f: CoreDumpFile,
        sink: BinaryIO,
        on_bytes: Optional[Callable[[int], None]] = None,
    ) -> Tuple[str, int]:
        hashing = HashingSink(sink)
        self._exec(
            f.namespace,
            f.pod,
            f.container,
            self._in_core_dir('exec cat "./$2"', f.path),
            hashing,
            self.config.transfer_timeout_seconds,
            on_bytes=on_bytes,
        )
        return hashing.hexdigest(), hashing.size
