"""Retrieve CMS snapshots from temporary Kubernetes workers."""

from time import monotonic, sleep
from typing import Callable

from kubernetes import client
from kubernetes.stream import stream
from kubernetes.client.exceptions import ApiException

import base64
import binascii
import hashlib
import tempfile
import zipfile
import json

from pathlib import Path

from app.cms.job_service import DIAGNOSTICS_NAMESPACE


CMS_ARCHIVE_PATH = "/artifacts/snapshot.zip"


class CmsCollectionError(RuntimeError):
    """Raised when a CMS worker cannot provide its snapshot."""


def wait_for_cms_worker_pod(
    core_api: client.CoreV1Api,
    job_name: str,
    timeout_seconds: int = 90,
    poll_interval: float = 1.0,
    check_cancelled: Callable[[], None] | None = None,
) -> str:
    """Wait for a CMS Job's worker Pod to start running."""

    deadline = monotonic() + timeout_seconds
    selector = f"batch.kubernetes.io/job-name={job_name}"

    while monotonic() < deadline:
        if check_cancelled:
            check_cancelled()

        response = core_api.list_namespaced_pod(
            namespace=DIAGNOSTICS_NAMESPACE,
            label_selector=selector,
            _request_timeout=10,
        )

        for pod in response.items:
            phase = pod.status.phase

            if phase == "Running":
                return pod.metadata.name

            if phase in ("Failed", "Succeeded"):
                raise CmsCollectionError(
                    f"CMS worker {pod.metadata.name} "
                    f"terminated before retrieval: {phase}"
                )

        sleep(poll_interval)

    raise CmsCollectionError(
        f"CMS worker for Job {job_name} did not start in time"
    )


def wait_for_cms_archive(
    core_api: client.CoreV1Api,
    pod_name: str,
    timeout_seconds: int = 600,
    poll_interval: float = 2.0,
    check_cancelled: Callable[[], None] | None = None,
) -> None:
    """Wait until the CMS worker has finished creating its snapshot."""

    deadline = monotonic() + timeout_seconds

    while monotonic() < deadline:
        if check_cancelled:
            check_cancelled()

        pod = core_api.read_namespaced_pod(
            name=pod_name,
            namespace=DIAGNOSTICS_NAMESPACE,
            _request_timeout=10,
        )

        if pod.status.phase in ("Failed", "Succeeded"):
            raise CmsCollectionError(
                f"CMS worker {pod_name} terminated before retrieval"
            )

        if pod.status.phase == "Running":
            try:
                output = stream(
                    core_api.connect_get_namespaced_pod_exec,
                    pod_name,
                    DIAGNOSTICS_NAMESPACE,
                    container="cms-worker",
                    command=[
                        "sh",
                        "-c",
                        "if [ -f /artifacts/.done ] && "
                        "[ -f /artifacts/snapshot.zip ]; then "
                        "echo CMS_ARCHIVE_READY; fi",
                    ],
                    stderr=False,
                    stdin=False,
                    stdout=True,
                    tty=False,
                    _preload_content=True,
                    _request_timeout=10,
                )

                if output.strip() == "CMS_ARCHIVE_READY":
                    if check_cancelled:
                        check_cancelled()
                    return

            except ApiException as exc:
                # Container startup or API interruptions may be temporary.
                if exc.status not in (
                    400, 409, 429, 500, 502, 503, 504
                ):
                    raise CmsCollectionError(
                        f"Cannot inspect CMS worker {pod_name}"
                    ) from exc

        sleep(poll_interval)

    raise CmsCollectionError(
        f"Timed out waiting for CMS snapshot from {pod_name}"
    )

MAX_CMS_ARCHIVE_BYTES = 4 * 1024 * 1024 * 1024
CMS_CHUNK_BYTES = 512 * 1024


def exec_cms_worker_command(
    core_api: client.CoreV1Api,
    pod_name: str,
    command: list[str],
) -> str:
    """Execute a command inside the CMS worker container."""

    try:
        return stream(
            core_api.connect_get_namespaced_pod_exec,
            pod_name,
            DIAGNOSTICS_NAMESPACE,
            container="cms-worker",
            command=command,
            stderr=False,
            stdin=False,
            stdout=True,
            tty=False,
            _preload_content=True,
            _request_timeout=30,
        )

    except ApiException as exc:
        raise CmsCollectionError(
            f"Unable to execute command in CMS worker {pod_name}"
        ) from exc


def retrieve_cms_archive(
    core_api: client.CoreV1Api,
    pod_name: str,
    destination: Path,
    max_bytes: int = MAX_CMS_ARCHIVE_BYTES,
    chunk_bytes: int = CMS_CHUNK_BYTES,
    timeout_seconds: int = 300,
    check_cancelled: Callable[[], None] | None = None,
) -> Path:
    """Download and verify a CMS snapshot from its worker Pod."""

    deadline = monotonic() + timeout_seconds

    if chunk_bytes <= 0 or max_bytes <= 0:
        raise ValueError("Archive size limits must be positive")

    if check_cancelled:
        check_cancelled()

    # Obtain the size and SHA-256 hash from the worker.
    metadata = exec_cms_worker_command(
        core_api,
        pod_name,
        [
            "sh",
            "-c",
            f"stat -c %s {CMS_ARCHIVE_PATH}; "
            f"sha256sum {CMS_ARCHIVE_PATH}",
        ],
    )

    try:
        fields = metadata.split()
        archive_size = int(fields[0])
        expected_hash = fields[1]

        if (
            len(expected_hash) != 64
            or any(c not in "0123456789abcdef" for c in expected_hash)
        ):
            raise ValueError("Invalid checksum")

    except (ValueError, IndexError) as exc:
        raise CmsCollectionError(
            "Invalid CMS archive metadata"
        ) from exc

    if not 0 < archive_size <= max_bytes:
        raise CmsCollectionError(
            f"CMS archive exceeds allowed size: {archive_size}"
        )

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)

    temporary_path = None
    checksum = hashlib.sha256()

    try:
        with tempfile.NamedTemporaryFile(
            dir=destination.parent,
            suffix=".partial",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)

            for offset in range(0, archive_size, chunk_bytes):
                if check_cancelled:
                    check_cancelled()

                if monotonic() >= deadline:
                    raise CmsCollectionError(
                        "CMS archive retrieval timed out"
                    )

                length = min(
                    chunk_bytes,
                    archive_size - offset,
                )

                encoded = exec_cms_worker_command(
                    core_api,
                    pod_name,
                    [
                        "python3",
                        "-c",
                        "import sys, base64\n"
                        "with open(sys.argv[1], 'rb') as f:\n"
                        "    f.seek(int(sys.argv[2]))\n"
                        "    data = f.read(int(sys.argv[3]))\n"
                        "    print(base64.b64encode(data).decode())",
                        CMS_ARCHIVE_PATH,
                        str(offset),
                        str(length),
                    ],
                )

                try:
                    decoded = base64.b64decode(
                        encoded.strip(),
                        validate=True,
                    )
                except (ValueError, binascii.Error) as exc:
                    raise CmsCollectionError(
                        "Invalid CMS archive chunk"
                    ) from exc

                if len(decoded) != length:
                    raise CmsCollectionError(
                        "Incomplete CMS archive chunk"
                    )

                temporary.write(decoded)
                checksum.update(decoded)

        if checksum.hexdigest() != expected_hash:
            raise CmsCollectionError(
                "CMS archive checksum mismatch"
            )

        # Confirm that the downloaded file is a readable ZIP.
        with zipfile.ZipFile(temporary_path) as archive:
            bad_file = archive.testzip()

            if bad_file is not None:
                raise CmsCollectionError(
                    f"Corrupted CMS archive entry: {bad_file}"
                )

        if check_cancelled:
            check_cancelled()

        temporary_path.replace(destination)
        return destination

    finally:
        # Delete incomplete downloads, including after cancellation.
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

def read_cms_cleanup_warnings(
    core_api: client.CoreV1Api,
    pod_name: str,
) -> list[str]:
    """Retrieve server-side CMS cleanup warnings from the worker."""

    output = exec_cms_worker_command(
        core_api,
        pod_name,
        [
            "sh",
            "-c",
            "head -c 65537 /artifacts/cleanup_warnings.json",
        ],
    )

    if len(output.encode("utf-8")) > 65536:
        raise CmsCollectionError("CMS cleanup warning data is too large")

    try:
        warnings = json.loads(output)
    except json.JSONDecodeError as exc:
        raise CmsCollectionError(
            "Invalid CMS cleanup warning data"
        ) from exc

    if not isinstance(warnings, list) or any(
        not isinstance(warning, str) for warning in warnings
    ):
        raise CmsCollectionError(
            "Invalid CMS cleanup warning format"
        )

    return warnings