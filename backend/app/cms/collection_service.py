"""Orchestrate CMS snapshot collection through Kubernetes Jobs."""
import logging
import sys

from time import monotonic, sleep
from kubernetes.client.exceptions import ApiException
from app.cms.job_service import DIAGNOSTICS_NAMESPACE
from app.cms.archive_service import CmsCollectionError
from pathlib import Path
from typing import Callable
from app.cms.pending_cleanup import (validate_snapshot_name, record_pending_snapshot, remove_pending_snapshot,)

from kubernetes import client

from app.cms.job_service import (
    submit_cms_job,
    delete_cms_job,
)

from app.cms.archive_service import (
    wait_for_cms_worker_pod,
    wait_for_cms_archive,
    retrieve_cms_archive,
    read_cms_cleanup_warnings,
)

def ensure_no_cms_workers(
    core_api: client.CoreV1Api,
    batch_api: client.BatchV1Api,
) -> None:
    """Prevent a new CMS Job while an older one still exists."""

    selector = "app=cms-diagnostics"

    jobs = batch_api.list_namespaced_job(
        namespace=DIAGNOSTICS_NAMESPACE,
        label_selector=selector,
        _request_timeout=10,
    )

    pods = core_api.list_namespaced_pod(
        namespace=DIAGNOSTICS_NAMESPACE,
        label_selector=selector,
        _request_timeout=10,
    )

    if jobs.items or pods.items:
        raise CmsCollectionError(
            "A previous CMS Job is still running or cleaning up. "
            "Wait for its Kubernetes resources to be removed."
        )


def wait_for_cms_job_deleted(
    core_api: client.CoreV1Api,
    batch_api: client.BatchV1Api,
    job_name: str,
    timeout_seconds: int = 150,
    poll_interval: float = 2.0,
    capture_pending: bool = False,
) -> None:
    """Wait until the CMS Job and its worker Pods are removed."""

    deadline = monotonic() + timeout_seconds
    selector = f"batch.kubernetes.io/job-name={job_name}"

    while monotonic() < deadline:

        # Check whether the Job still exists.
        try:
            batch_api.read_namespaced_job(
                name=job_name,
                namespace=DIAGNOSTICS_NAMESPACE,
                _request_timeout=10,
            )
            job_deleted = False

        except ApiException as exc:
            if exc.status == 404:
                job_deleted = True
            else:
                raise

        # Check whether worker Pods still exist.
        pods = core_api.list_namespaced_pod(
            namespace=DIAGNOSTICS_NAMESPACE,
            label_selector=selector,
            _request_timeout=10,
        )

        # During unsuccessful or cancelled collections, preserve
        # snapshot filenames that appear while the Pod terminates.
        if capture_pending:
            for pod in pods.items:
                try:
                    filename = read_cms_snapshot_name(
                        core_api,
                        pod.metadata.name,
                    )

                    if filename is not None:
                        record_pending_snapshot(filename)

                except Exception:
                    logging.exception(
                        "Could not preserve CMS snapshot name from %s",
                        pod.metadata.name,
                    )

        if job_deleted and not pods.items:
            return

        sleep(poll_interval)

    raise CmsCollectionError(
        f"Timed out waiting for CMS Job {job_name} "
        "and its worker Pods to be deleted"
    )

def read_cms_snapshot_name(
    core_api: client.CoreV1Api,
    pod_name: str,
) -> str | None:
    """Find the CMS-generated snapshot name in worker logs."""

    try:
        logs = core_api.read_namespaced_pod_log(
            name=pod_name,
            namespace=DIAGNOSTICS_NAMESPACE,
            container="cms-worker",
            _request_timeout=10,
        )

    except ApiException as exc:
        # Logs may not be available while the container starts.
        if exc.status in (400, 404):
            return None

        raise

    # Search for the filename recorded by job_worker.py.
    for line in reversed(logs.splitlines()):
        if line.startswith("CMS_SNAPSHOT_DELETED:"):
            filename = line.split(":", 1)[1].strip()

            validate_snapshot_name(filename)

            # CMS confirmed deletion. Clear any stale record.
            remove_pending_snapshot(filename)

            return None
        
        if line.startswith("CMS_SNAPSHOT_NAMED:"):
            filename = line.split(":", 1)[1].strip()

            validate_snapshot_name(filename)

            return filename

    return None

def record_pending_cms_job_snapshots(
    core_api: client.CoreV1Api,
    job_name: str,
) -> None:
    """Preserve snapshot filenames before deleting a CMS Job."""

    selector = f"batch.kubernetes.io/job-name={job_name}"

    response = core_api.list_namespaced_pod(
        namespace=DIAGNOSTICS_NAMESPACE,
        label_selector=selector,
        _request_timeout=10,
    )

    for pod in response.items:
        filename = read_cms_snapshot_name(
            core_api,
            pod.metadata.name,
        )

        if filename is not None:
            record_pending_snapshot(filename)

def collect_cms_job_archive(
    core_api: client.CoreV1Api,
    batch_api: client.BatchV1Api,
    start_datetime: str,
    end_datetime: str,
    destination: Path,
    check_cancelled: Callable[[], None] | None = None,
    on_cleanup_warning: Callable[[str], None] | None = None,
) -> Path:
    """Collect a CMS snapshot and clean up its Kubernetes Job."""

    # Check cancellation before creating anything.
    if check_cancelled:
        check_cancelled()

    # Don't start another CMS worker while cleanup is underway.
    ensure_no_cms_workers(core_api, batch_api)

    if check_cancelled:
        check_cancelled()

    # Create the temporary CMS Job.
    job_name = submit_cms_job(
        batch_api=batch_api,
        start_datetime=start_datetime,
        end_datetime=end_datetime,
    )

    collection_completed = False

    try:
        if check_cancelled:
            check_cancelled()

        # Find the Pod created by the Job.
        pod_name = wait_for_cms_worker_pod(
            core_api,
            job_name,
            check_cancelled=check_cancelled,
        )

        # Wait until CMS has generated and downloaded the snapshot.
        wait_for_cms_archive(
            core_api,
            pod_name,
            check_cancelled=check_cancelled,
        )

        # Transfer the snapshot from Kubernetes to the laptop.
        archive_path = retrieve_cms_archive(
            core_api,
            pod_name,
            destination,
            check_cancelled=check_cancelled,
        )

        # Read server-side cleanup warnings even when no
        # warning callback was supplied.
        try:
            warnings = read_cms_cleanup_warnings(
                core_api,
                pod_name,
            )

        except Exception as exc:
            logging.warning(
                "Could not verify CMS cleanup status: %s",
                exc,
            )

            if on_cleanup_warning is not None:
                on_cleanup_warning(
                    f"Could not verify CMS cleanup status: {exc}"
                )

        else:
            for warning in warnings:
                if on_cleanup_warning is not None:
                    on_cleanup_warning(warning)

            if warnings:
                # The archive was collected, but its server-side
                # snapshot may still require deletion.
                try:
                    record_pending_cms_job_snapshots(
                        core_api,
                        job_name,
                    )
                except Exception:
                    logging.exception(
                        "Could not preserve CMS cleanup record for %s",
                        job_name,
                    )

        if check_cancelled:
            check_cancelled()

        collection_completed = True

        return archive_path

    finally:
        # Preserve any original cancellation or collection error.
        original_error = sys.exc_info()[0] is not None

        try:
            if not collection_completed:
                try:
                    record_pending_cms_job_snapshots(
                        core_api,
                        job_name,
                    )
                except Exception:
                    logging.exception(
                        "Unable to preserve CMS snapshot names for %s",
                        job_name,
                    )

            delete_cms_job(batch_api, job_name)

            wait_for_cms_job_deleted(
                core_api,
                batch_api,
                job_name,
                capture_pending = not collection_completed,
            )

            # Start deferred cleanup without blocking the collection.
            try:
                from app.cms.reconciliation_service import (
                    trigger_cms_reconciliation,
                )

                trigger_cms_reconciliation(
                    core_api,
                    batch_api,
                )

            except Exception:
                logging.exception(
                    "Could not schedule CMS snapshot reconciliation"
                )

        except Exception:
            logging.exception(
                "CMS Kubernetes cleanup incomplete for %s",
                job_name,
            )

            # Don't mask an existing cancellation/collection error.
            if not original_error:
                raise