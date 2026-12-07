"""Short-lived collector Job on the node, and file transfer out of it over exec.

The Job mounts the host core and crash directories read-only and just sleeps; the backend
execs ``stat``/``sha256sum``/``cat`` in it (see app.core.job_exec). Files are
streamed frame by frame straight to local disk, so a 150 MB core never sits in
the backend's memory.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from typing import BinaryIO, Callable, List, Optional, Tuple

from kubernetes import client

from app.core.job_exec import JobExecError, JobExecSession

from .config import CoreDumpConfig
from .parsing import (
    CRASH_SOURCE,
    LISTING_SCRIPT,
    TREE_SCRIPT,
    DirectoryListing,
    is_safe_relative_path,
    parse_listing,
    parse_tree,
)
from .schemas import CoreDumpFile, HostCoreConfig

CONTAINER_NAME = "collector"


class CoreDumpCollectionError(JobExecError):
    """The collector Job could not be run or a transfer failed."""


class HashingSink:
    """Pass writes through to `sink`, tracking their sha256 and size."""

    def __init__(self, sink: BinaryIO) -> None:
        self._sink = sink
        self._hasher = hashlib.sha256()
        self.size = 0

    def write(self, data: bytes) -> int:
        self._hasher.update(data)
        self.size += len(data)
        return self._sink.write(data)

    def hexdigest(self) -> str:
        return self._hasher.hexdigest()


def parse_sha256(output: str, path: str, error_cls: type) -> str:
    # A leading backslash marks an escaped filename; the digest follows it.
    digest = output.split(" ", 1)[0].strip().lstrip(chr(92))
    if len(digest) != 64:
        raise error_cls(f"Unexpected sha256sum output for {path}")
    return digest


def build_collector_job(config: CoreDumpConfig) -> client.V1Job:
    """Pure: the collector Job. Read-only host mounts, no API token, minimal caps.

    Also used by the Prometheus collector, whose config has the same fields
    apart from ``crash_host_dir``, so it never gets the crash mount.
    """
    # (volume name, host path, hostPath type, mount path)
    mounts = [("cores", config.host_dir, "Directory", config.mount_path)]
    crash_host_dir = getattr(config, "crash_host_dir", None)
    if crash_host_dir:
        # Not every host has /var/crash yet; "Directory" would then keep the
        # whole pod from starting, so an empty one is created instead.
        mounts.append(
            ("crash", crash_host_dir, "DirectoryOrCreate", config.crash_mount_path)
        )
    labels = {"app": config.job_prefix}
    container = client.V1Container(
        name=CONTAINER_NAME,
        image=config.image,
        image_pull_policy=config.image_pull_policy,
        command=["sleep", str(config.job_deadline_seconds)],
        resources=client.V1ResourceRequirements(
            requests={"cpu": "50m", "memory": "32Mi"},
            limits={"cpu": "500m", "memory": "64Mi"},
        ),
        security_context=client.V1SecurityContext(
            run_as_user=0,
            run_as_group=0,
            allow_privilege_escalation=False,
            read_only_root_filesystem=True,
            # Cores are 0600 and owned by the crashing process's uid, so root
            # needs DAC_READ_SEARCH to read them. Nothing else.
            capabilities=client.V1Capabilities(
                drop=["ALL"], add=["DAC_READ_SEARCH"]
            ),
            seccomp_profile=client.V1SeccompProfile(type="RuntimeDefault"),
        ),
        volume_mounts=[
            client.V1VolumeMount(name=name, mount_path=target, read_only=True)
            for name, _, _, target in mounts
        ],
    )
    pod_spec = client.V1PodSpec(
        restart_policy="Never",
        node_name=config.node_name,
        automount_service_account_token=False,
        enable_service_links=False,
        termination_grace_period_seconds=0,
        containers=[container],
        volumes=[
            client.V1Volume(
                name=name,
                host_path=client.V1HostPathVolumeSource(path=path, type=kind),
            )
            for name, path, kind, _ in mounts
        ],
    )
    return client.V1Job(
        api_version="batch/v1",
        kind="Job",
        metadata=client.V1ObjectMeta(
            name=f"{config.job_prefix}-{uuid.uuid4().hex[:8]}",
            namespace=config.namespace,
            labels=labels,
        ),
        spec=client.V1JobSpec(
            backoff_limit=0,
            active_deadline_seconds=config.job_deadline_seconds,
            ttl_seconds_after_finished=config.job_ttl_seconds,
            template=client.V1PodTemplateSpec(
                metadata=client.V1ObjectMeta(labels=labels), spec=pod_spec
            ),
        ),
    )


class CollectorSession(JobExecSession):
    """Collector Job lifecycle plus the core-dump operations run inside it."""

    def __init__(
        self,
        core: client.CoreV1Api,
        batch: client.BatchV1Api,
        config: CoreDumpConfig,
        sleep: Callable[[float], None] = time.sleep,
        error_cls: type = CoreDumpCollectionError,
    ) -> None:
        super().__init__(
            core,
            batch,
            build_collector_job(config),
            CONTAINER_NAME,
            startup_timeout_seconds=config.startup_timeout_seconds,
            poll_interval_seconds=config.poll_interval_seconds,
            sleep=sleep,
            error_cls=error_cls,
        )
        self.config = config

    def _in_core_dir(
        self, script: str, *args: str, root: Optional[str] = None
    ) -> List[str]:
        root = root or self.config.mount_path
        return ["sh", "-c", f'cd "$1" && {script}', "sh", root, *args]

    def list_files(self) -> Tuple[List[CoreDumpFile], HostCoreConfig]:
        """Cores written under the core directory (``/var/log/files``)."""
        return parse_listing(self.exec_text(self._in_core_dir(LISTING_SCRIPT)))

    def list_crash_files(self) -> DirectoryListing:
        """Everything under the host's crash directory (``/var/crash``)."""
        output = self.exec_text(
            self._in_core_dir(TREE_SCRIPT, root=self.config.crash_mount_path),
            timeout_seconds=300,
        )
        return parse_tree(output, CRASH_SOURCE)

    def _root_for(self, f: CoreDumpFile) -> str:
        if f.source == CRASH_SOURCE:
            return self.config.crash_mount_path
        return self.config.mount_path

    def remote_sha256(self, f: CoreDumpFile) -> str:
        self._require_safe(f.path)
        output = self.exec_text(
            self._in_core_dir('sha256sum "./$2"', f.path, root=self._root_for(f)),
            timeout_seconds=self.config.transfer_timeout_seconds,
        )
        return parse_sha256(output, f.path, self._error)

    def fetch_file(
        self,
        f: CoreDumpFile,
        sink: BinaryIO,
        on_bytes: Optional[Callable[[int], None]] = None,
    ) -> Tuple[str, int]:
        return self.fetch(f.path, sink, on_bytes=on_bytes, root=self._root_for(f))

    def fetch(
        self,
        path: str,
        sink: BinaryIO,
        on_bytes: Optional[Callable[[int], None]] = None,
        root: Optional[str] = None,
    ) -> Tuple[str, int]:
        """Stream one file into `sink`; returns (sha256, size) of what arrived."""
        self._require_safe(path)
        hashing = HashingSink(sink)
        self.exec(
            self._in_core_dir('exec cat "./$2"', path, root=root),
            hashing,
            self.config.transfer_timeout_seconds,
            on_bytes=on_bytes,
        )
        return hashing.hexdigest(), hashing.size

    def _require_safe(self, path: str) -> None:
        if not is_safe_relative_path(path):
            raise self._error(f"Refusing unsafe path: {path!r}")
