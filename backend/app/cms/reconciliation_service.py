"""Retry cleanup of CMS snapshots left by interrupted collections."""

import logging
from time import monotonic, sleep
from threading import Lock, Thread
from kubernetes import client

from app.cms.job_service import (
    DIAGNOSTICS_NAMESPACE,
    submit_cms_cleanup_job,
    delete_cms_job,
)

from app.cms.pending_cleanup import (
    list_pending_snapshots,
    remove_pending_snapshot,
)

from app.cms.collection_service import wait_for_cms_job_deleted


logger = logging.getLogger(__name__)
_reconciliation_lock = Lock()


class CmsCleanupError(RuntimeError):
    """Raised when a CMS snapshot cleanup Job fails."""


def wait_for_cms_cleanup_job(
    batch_api: client.BatchV1Api,
    job_name: str,
    timeout_seconds: int = 135,
    poll_interval: float = 2.0,
) -> None:
    """Wait for Kubernetes to confirm successful snapshot deletion."""

    deadline = monotonic() + timeout_seconds

    while monotonic() < deadline:
        job = batch_api.read_namespaced_job_status(
            name=job_name,
            namespace=DIAGNOSTICS_NAMESPACE,
            _request_timeout=10,
        )

        status = job.status

        if status.succeeded:
            return

        if status.failed or any(
            condition.type == "Failed"
            and condition.status == "True"
            for condition in (status.conditions or [])
        ):
            raise CmsCleanupError(
                f"CMS cleanup Job {job_name} failed"
            )

        sleep(poll_interval)

    raise CmsCleanupError(
        f"CMS cleanup Job {job_name} timed out"
    )


def reconcile_pending_cms_snapshots(
    core_api: client.CoreV1Api,
    batch_api: client.BatchV1Api,
    max_snapshots: int = 1,
) -> dict[str, str]:
    """Attempt cleanup for previously recorded CMS snapshots."""

    if max_snapshots < 1:
        raise ValueError("max_snapshots must be positive")

    results = {}

    for filename in list_pending_snapshots()[:max_snapshots]:
        job_name = None

        try:
            # Launch a dedicated, low-resource cleanup worker.
            job_name = submit_cms_cleanup_job(
                batch_api,
                filename,
            )

            # Don't assume deletion succeeded just because
            # Kubernetes accepted the Job.
            wait_for_cms_cleanup_job(
                batch_api,
                job_name,
            )

            # CMS deletion succeeded. Remove its local record.
            remove_pending_snapshot(filename)

            results[filename] = "deleted"

        except Exception as exc:
            # Keep the record so cleanup can be attempted again.
            results[filename] = f"pending: {exc}"

            logger.warning(
                "CMS snapshot %s still needs cleanup: %s",
                filename,
                exc,
            )

        finally:
            if job_name is not None:
                try:
                    delete_cms_job(batch_api, job_name)

                    wait_for_cms_job_deleted(
                        core_api,
                        batch_api,
                        job_name,
                    )

                except Exception:
                    logger.exception(
                        "Unable to fully remove CMS cleanup Job %s",
                        job_name,
                    )

    return results

def trigger_cms_reconciliation(
    core_api: client.CoreV1Api,
    batch_api: client.BatchV1Api,
) -> bool:
    """Start cleanup in another thread without blocking collection."""

    # Nothing to clean up.
    if not list_pending_snapshots():
        return False

    # Prevent overlapping reconciliations in this backend process.
    if not _reconciliation_lock.acquire(blocking=False):
        return False

    def run_reconciliation():
        try:
            reconcile_pending_cms_snapshots(
                core_api,
                batch_api,
            )
        except Exception:
            logger.exception(
                "Background CMS reconciliation failed"
            )
        finally:
            _reconciliation_lock.release()

    try:
        worker = Thread(
            target=run_reconciliation,
            name="cms-reconciliation",
            daemon=True,
        )
        worker.start()
    except Exception:
        _reconciliation_lock.release()
        raise

    return True