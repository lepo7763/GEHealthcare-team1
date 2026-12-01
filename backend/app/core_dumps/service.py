"""List core/crash dumps and package them into the diagnostic zip.

Three sources: the node's ``/var/crash`` (all of it) and ``/var/log/files``
(cores), plus ``/var/corefiles`` in each application container that has one.
"""

from __future__ import annotations

import os
import tempfile
import zipfile
from typing import Callable, List, Optional, Tuple, Union

from kubernetes import client

from app.core.workdir import work_dir

from app.log_collection.progress import (
    CORE_DUMPS_LABEL,
    CORE_DUMPS_SERVICE_ID,
    tracker,
)
from app.log_collection.schemas import (
    CollectedService,
    LogCollectionManifest,
    LogErrorEntry,
)

from .collector import CollectorSession, CoreDumpCollectionError
from .containers import ContainerFindings, ContainerSource
from .config import CoreDumpConfig, get_core_dump_config
from .parsing import archive_name, select_files
from .schemas import (
    CollectedCoreDump,
    ContainerScan,
    CoreDumpCollectionSummary,
    CoreDumpFile,
    CoreDumpListResponse,
    CoreDumpParams,
    HostCoreConfig,
)

SUMMARY_PATH = "core-dumps/core_dumps.json"
_MB = 1024 * 1024

SessionFactory = Callable[..., CollectorSession]
ContainerFactory = Callable[..., ContainerSource]
FileSource = Union[CollectorSession, ContainerSource]


def _list_node_files(
    session: CollectorSession, config: CoreDumpConfig
) -> Tuple[List[CoreDumpFile], HostCoreConfig, List[str], List[str]]:
    """(files, host core config, skipped /var/crash symlinks, warnings).

    A /var/crash failure is a warning so it can't cost the other node cores.
    """
    files, host_config = session.list_files()
    try:
        crash = session.list_crash_files()
    except CoreDumpCollectionError as e:
        return files, host_config, [], [f"Could not list {config.crash_host_dir}: {e}"]
    warnings = [f"{config.crash_host_dir}: {message}" for message in crash.errors]
    return [*files, *crash.files], host_config, crash.symlinks, warnings


def list_core_dumps(
    core: client.CoreV1Api,
    batch: client.BatchV1Api,
    config: Optional[CoreDumpConfig] = None,
    session_factory: SessionFactory = CollectorSession,
    container_factory: ContainerFactory = ContainerSource,
) -> CoreDumpListResponse:
    """What's there right now (newest first), plus the host core config."""
    config = config or get_core_dump_config()
    with session_factory(core, batch, config) as session:
        node_files, host_config, _, warnings = _list_node_files(session, config)
        pod_name, node_name = session.pod_name, session.node_name

    try:
        findings = container_factory(core, config).scan()
    except CoreDumpCollectionError as e:
        findings = ContainerFindings()
        warnings.append(str(e))

    files = sorted(
        [*node_files, *findings.files],
        key=lambda f: (f.time_utc, f.path),
        reverse=True,
    )
    return CoreDumpListResponse(
        files=files,
        total_bytes=sum(f.size_bytes for f in files),
        host_config=host_config,
        host_dir=config.host_dir,
        crash_dir=config.crash_host_dir,
        container_dir=config.container_dir,
        # Only those worth reporting; most containers lack the directory.
        containers=[c for c in findings.scans if c.status != "absent"],
        warnings=warnings,
        collector_pod=pod_name,
        node=node_name,
    )


def _compression_for(path: str) -> int:
    # Cores are already gzipped by the platform; don't burn CPU re-deflating.
    return zipfile.ZIP_STORED if path.endswith(".gz") else zipfile.ZIP_DEFLATED


def _zip_date(f: CoreDumpFile):
    t = f.mtime_utc
    return (max(t.year, 1980), t.month, t.day, t.hour, t.minute, t.second)


def _add_error(
    manifest: LogCollectionManifest,
    pod: str,
    path: str,
    reason: str,
    namespace: str = "(node)",
) -> None:
    manifest.errors.append(
        LogErrorEntry(
            namespace=namespace,
            pod=pod,
            container=path,
            reason=reason,
            service=CORE_DUMPS_SERVICE_ID,
        )
    )


def _fetch_one(
    source: FileSource,
    f: CoreDumpFile,
    zf: zipfile.ZipFile,
    workdir: str,
    on_bytes: Callable[[int], None],
) -> CollectedCoreDump:
    """Stream one file to a temp file, verify sha256 against the origin, zip it."""
    expected = source.remote_sha256(f)
    fd, local = tempfile.mkstemp(dir=workdir, prefix="core-")
    try:
        with os.fdopen(fd, "wb") as out:
            digest, size = source.fetch_file(f, out, on_bytes=on_bytes)
        if digest != expected:
            raise CoreDumpCollectionError(
                f"Checksum mismatch for {f.path} (file changed during transfer?)"
            )
        arcname = archive_name(f)
        info = zipfile.ZipInfo(arcname, date_time=_zip_date(f))
        info.compress_type = _compression_for(f.path)
        with open(local, "rb") as src, zf.open(
            info, "w", force_zip64=size >= (1 << 31)
        ) as dst:
            while chunk := src.read(1024 * 1024):
                tracker.check_cancelled()
                dst.write(chunk)
        return CollectedCoreDump(
            file=f, archive_path=arcname, sha256=digest, status="collected"
        )
    finally:
        try:
            os.unlink(local)
        except OSError:
            pass


class _Collection:
    """Progress and per-file results shared by the node and container phases."""

    def __init__(
        self,
        zf: zipfile.ZipFile,
        manifest: LogCollectionManifest,
        summary: CoreDumpCollectionSummary,
        workdir: str,
    ) -> None:
        self.zf = zf
        self.manifest = manifest
        self.summary = summary
        self.workdir = workdir
        self.written: List[str] = []
        self.done_bytes = 0

    def add_available(self, files: List[CoreDumpFile]) -> None:
        self.summary.available_count += len(files)
        self.summary.available_bytes += sum(f.size_bytes for f in files)

    def set_total(self, files: List[CoreDumpFile]) -> None:
        total_bytes = sum(f.size_bytes for f in files)
        tracker.set_service_total(
            CORE_DUMPS_SERVICE_ID, -(-total_bytes // _MB), unit="MB"
        )

    def _show_bytes(self) -> None:
        tracker.set_service_completed(CORE_DUMPS_SERVICE_ID, self.done_bytes // _MB)

    def _on_bytes(self, n: int) -> None:
        self.done_bytes += n
        self._show_bytes()

    def fetch_all(
        self, source: FileSource, files: List[CoreDumpFile], node_pod: str = ""
    ) -> None:
        for f in files:
            start = self.done_bytes
            label = (
                f"{f.namespace}/{f.pod}/{f.container}: {f.path}" if f.pod else f.path
            )
            tracker.set_service_current(CORE_DUMPS_SERVICE_ID, label)
            try:
                record = _fetch_one(source, f, self.zf, self.workdir, self._on_bytes)
                self.written.append(record.archive_path)
            except CoreDumpCollectionError as e:
                record = CollectedCoreDump(file=f, status="error", error=str(e))
                if f.pod:
                    _add_error(
                        self.manifest,
                        f.pod,
                        f.container,
                        f"{f.path}: {e}",
                        namespace=f.namespace,
                    )
                else:
                    _add_error(self.manifest, node_pod, f.path, str(e))
                tracker.record_error(CORE_DUMPS_SERVICE_ID, str(e))
            # Keep the bar honest whether the file made it or not.
            self.done_bytes = start + f.size_bytes
            self._show_bytes()
            self.summary.collected.append(record)


def _report_scan_problems(
    manifest: LogCollectionManifest, scans: List[ContainerScan]
) -> int:
    """Record containers whose core files may have been missed; count them."""
    problems = [s for s in scans if s.error and s.status != "no_shell"]
    for scan in problems:
        _add_error(
            manifest, scan.pod, scan.container, scan.error, namespace=scan.namespace
        )
    return len(problems)


def collect_core_dumps_into(
    zf: zipfile.ZipFile,
    manifest: LogCollectionManifest,
    core: client.CoreV1Api,
    batch: client.BatchV1Api,
    params: CoreDumpParams,
    config: Optional[CoreDumpConfig] = None,
    session_factory: SessionFactory = CollectorSession,
    container_factory: ContainerFactory = ContainerSource,
) -> None:
    """Collect the selected dumps into `zf` and record the result in `manifest`.

    Never raises for collection problems: a failed Job, container or file is
    recorded in the manifest (and core_dumps.json) so the rest of the package
    survives. The node and container sources fail independently.
    """
    config = config or get_core_dump_config()
    tracker.set_service_total(CORE_DUMPS_SERVICE_ID, 0, unit="MB")

    summary = CoreDumpCollectionSummary(
        host_dir=config.host_dir,
        crash_dir=config.crash_host_dir,
        container_dir=config.container_dir,
        filters=params,
        host_config=HostCoreConfig(),
        available_count=0,
        available_bytes=0,
    )
    service_errors: List[str] = []

    def source_failed(source: str, message: str) -> None:
        service_errors.append(message)
        _add_error(manifest, source, "(all)", message)

    workdir = tempfile.mkdtemp(prefix="core-dumps-", dir=work_dir())
    collection = _Collection(zf, manifest, summary, workdir)

    try:
        # Containers are listed first so the progress total covers everything.
        containers: Optional[ContainerSource] = None
        container_files: List[CoreDumpFile] = []
        try:
            containers = container_factory(core, config)
            findings = containers.scan(
                on_container=lambda name: tracker.set_service_current(
                    CORE_DUMPS_SERVICE_ID, f"Checking {name}"
                )
            )
            summary.containers = findings.scans
            collection.add_available(findings.files)
            container_files = select_files(findings.files, params)
        except Exception as e:  # don't let this sink the node dumps
            source_failed("(containers)", f"Container core file collection failed: {e}")

        node_listed = False
        try:
            tracker.set_service_current(CORE_DUMPS_SERVICE_ID, "Starting collector pod")
            with session_factory(core, batch, config) as session:
                summary.node = session.node_name
                tracker.set_service_current(CORE_DUMPS_SERVICE_ID, "Listing node files")
                files, summary.host_config, symlinks, warnings = _list_node_files(
                    session, config
                )
                summary.skipped_crash_symlinks = symlinks
                for warning in warnings:
                    summary.warnings.append(warning)
                    _add_error(
                        manifest, session.pod_name or "", config.crash_host_dir, warning
                    )
                collection.add_available(files)
                node_files = select_files(files, params)
                collection.set_total([*node_files, *container_files])
                node_listed = True
                collection.fetch_all(session, node_files, session.pod_name or "")
        except CoreDumpCollectionError as e:
            source_failed("(collector)", str(e))
        except Exception as e:  # don't let this sink the container dumps
            source_failed("(collector)", f"Core dump collection failed: {e}")
        if not node_listed:
            collection.set_total(container_files)

        if containers is not None:
            try:
                collection.fetch_all(containers, container_files)
            except Exception as e:  # don't let an unexpected failure sink other services
                source_failed(
                    "(containers)", f"Container core file collection failed: {e}"
                )
    finally:
        try:
            os.rmdir(workdir)
        except OSError:
            pass

    unchecked = _report_scan_problems(manifest, summary.containers)
    zf.writestr(SUMMARY_PATH, summary.model_dump_json(indent=2))
    files_out = [*collection.written, SUMMARY_PATH]
    manifest.collected_files.extend(files_out)

    if service_errors:
        service_error = "; ".join(service_errors)
        tracker.fail_service(CORE_DUMPS_SERVICE_ID, service_error)
        manifest.services.append(
            CollectedService(
                id=CORE_DUMPS_SERVICE_ID,
                label=CORE_DUMPS_LABEL,
                status="error",
                files=files_out,
                error=service_error,
            )
        )
        return

    tracker.complete_service(CORE_DUMPS_SERVICE_ID)
    failed = sum(1 for r in summary.collected if r.status == "error")
    notes = []
    if failed:
        notes.append(f"{failed} core file(s) could not be collected.")
    if unchecked:
        notes.append(f"{unchecked} container(s) could not be fully checked.")
    notes.extend(summary.warnings)
    manifest.services.append(
        CollectedService(
            id=CORE_DUMPS_SERVICE_ID,
            label=CORE_DUMPS_LABEL,
            status="done",
            files=files_out,
            error=" ".join(notes) or None,
        )
    )
