from pathlib import Path
from unittest.mock import Mock

import pytest

from app.cms import collection_service
from app.cms.archive_service import CmsCollectionError
from app.log_collection.progress import CollectionCancelled


def setup_mocks(monkeypatch, tmp_path):
    """Mock each stage of CMS Job collection."""

    submit = Mock(return_value="cms-diagnostics-test123")
    wait_pod = Mock(return_value="cms-diagnostics-test123-pod")
    wait_archive = Mock()
    retrieve = Mock(return_value=tmp_path / "snapshot.zip")
    delete = Mock()

    monkeypatch.setattr(
        collection_service, "submit_cms_job", submit
    )
    monkeypatch.setattr(
        collection_service, "wait_for_cms_worker_pod", wait_pod
    )
    monkeypatch.setattr(
        collection_service, "wait_for_cms_archive", wait_archive
    )
    monkeypatch.setattr(
        collection_service, "retrieve_cms_archive", retrieve
    )
    monkeypatch.setattr(
        collection_service, "delete_cms_job", delete
    )

    monkeypatch.setattr(
        collection_service,
        "ensure_no_cms_workers",
        Mock(),
    )

    monkeypatch.setattr(
        collection_service,
        "wait_for_cms_job_deleted",
        Mock(),
    )

    monkeypatch.setattr(
        collection_service,
        "record_pending_cms_job_snapshots",
        Mock(),
    )

    return submit, wait_pod, wait_archive, retrieve, delete


def test_collect_cms_job_archive_success(monkeypatch, tmp_path):
    submit, wait_pod, wait_archive, retrieve, delete = (
        setup_mocks(monkeypatch, tmp_path)
    )

    core_api = Mock()
    batch_api = Mock()
    destination = tmp_path / "snapshot.zip"

    result = collection_service.collect_cms_job_archive(
        core_api,
        batch_api,
        "2026-12-01T14:00:00.000",
        "2026-12-01T14:15:00.000",
        destination,
    )

    assert result == destination

    submit.assert_called_once()
    wait_pod.assert_called_once()
    wait_archive.assert_called_once()
    retrieve.assert_called_once_with(
        core_api,
        "cms-diagnostics-test123-pod",
        destination,
        check_cancelled=None,
    )
    delete.assert_called_once_with(
        batch_api,
        "cms-diagnostics-test123",
    )


def test_collect_cms_job_archive_failure_cleanup(
    monkeypatch, tmp_path
):
    submit, wait_pod, wait_archive, retrieve, delete = (
        setup_mocks(monkeypatch, tmp_path)
    )

    wait_archive.side_effect = CmsCollectionError(
        "CMS snapshot unavailable"
    )

    with pytest.raises(
        CmsCollectionError,
        match="CMS snapshot unavailable",
    ):
        collection_service.collect_cms_job_archive(
            Mock(),
            Mock(),
            "2026-12-01T14:00:00.000",
            "2026-12-01T14:15:00.000",
            tmp_path / "snapshot.zip",
        )

    retrieve.assert_not_called()
    delete.assert_called_once()


def test_collect_cms_job_archive_cancel_cleanup(
    monkeypatch, tmp_path
):
    submit, wait_pod, wait_archive, retrieve, delete = (
        setup_mocks(monkeypatch, tmp_path)
    )

    checks = 0

    def check_cancelled():
        nonlocal checks
        checks += 1

        # Cancel immediately after the Job was submitted.
        if checks == 3:
            raise CollectionCancelled()

    with pytest.raises(CollectionCancelled):
        collection_service.collect_cms_job_archive(
            Mock(),
            Mock(),
            "2026-12-01T14:00:00.000",
            "2026-12-01T14:15:00.000",
            tmp_path / "snapshot.zip",
            check_cancelled=check_cancelled,
        )

    assert checks == 3
    submit.assert_called_once()
    wait_pod.assert_not_called()
    retrieve.assert_not_called()
    delete.assert_called_once()

def test_prevent_overlapping_cms_workers():
    core_api = Mock()
    batch_api = Mock()

    # Simulate an older CMS Job still terminating.
    batch_api.list_namespaced_job.return_value.items = [
        Mock()
    ]

    core_api.list_namespaced_pod.return_value.items = []

    with pytest.raises(
        CmsCollectionError,
        match="previous CMS Job",
    ):
        collection_service.ensure_no_cms_workers(
            core_api,
            batch_api,
        )

def test_wait_for_cms_job_deleted(monkeypatch):
    from kubernetes.client.exceptions import ApiException

    core_api = Mock()
    batch_api = Mock()

    # First check: Job and Pod still exist.
    # Second check: both are gone.
    batch_api.read_namespaced_job.side_effect = [
        Mock(),
        ApiException(status=404),
    ]

    core_api.list_namespaced_pod.side_effect = [
        Mock(items=[Mock()]),
        Mock(items=[]),
    ]

    # Avoid waiting during the unit test.
    monkeypatch.setattr(
        collection_service,
        "sleep",
        lambda seconds: None,
    )

    collection_service.wait_for_cms_job_deleted(
        core_api,
        batch_api,
        "cms-diagnostics-test",
    )

    assert batch_api.read_namespaced_job.call_count == 2
    assert core_api.list_namespaced_pod.call_count == 2

def test_read_cms_snapshot_name():
    core_api = Mock()

    core_api.read_namespaced_pod_log.return_value = (
        "Starting CMS snapshot collection\n"
        "CMS_SNAPSHOT_NAMED:SerialUnknown_test.zip\n"
        "Waiting for snapshot\n"
    )

    result = collection_service.read_cms_snapshot_name(
        core_api,
        "cms-worker-test",
    )

    assert result == "SerialUnknown_test.zip"

    core_api.read_namespaced_pod_log.assert_called_once_with(
        name="cms-worker-test",
        namespace="iomt-integration",
        container="cms-worker",
        _request_timeout=10,
    )


def test_read_cms_snapshot_name_not_available():
    core_api = Mock()

    core_api.read_namespaced_pod_log.return_value = (
        "Starting CMS snapshot collection\n"
    )

    result = collection_service.read_cms_snapshot_name(
        core_api,
        "cms-worker-test",
    )

    assert result is None

def test_record_pending_cms_job_snapshots(monkeypatch):
    core_api = Mock()

    pod = Mock()
    pod.metadata.name = "cms-diagnostics-test-pod"

    core_api.list_namespaced_pod.return_value.items = [pod]

    read_name = Mock(
        return_value="SerialUnknown_test.zip"
    )

    record_pending = Mock()

    monkeypatch.setattr(
        collection_service,
        "read_cms_snapshot_name",
        read_name,
    )

    monkeypatch.setattr(
        collection_service,
        "record_pending_snapshot",
        record_pending,
    )

    collection_service.record_pending_cms_job_snapshots(
        core_api,
        "cms-diagnostics-test",
    )

    read_name.assert_called_once_with(
        core_api,
        "cms-diagnostics-test-pod",
    )

    record_pending.assert_called_once_with(
        "SerialUnknown_test.zip"
    )

def test_capture_snapshot_name_during_termination(monkeypatch):
    from kubernetes.client.exceptions import ApiException

    core_api = Mock()
    batch_api = Mock()

    pod = Mock()
    pod.metadata.name = "cms-diagnostics-test-pod"

    # The Job exists initially, then disappears.
    batch_api.read_namespaced_job.side_effect = [
        Mock(),
        ApiException(status=404),
        ApiException(status=404),
    ]

    # The Pod remains during cleanup, then disappears.
    core_api.list_namespaced_pod.side_effect = [
        Mock(items=[pod]),
        Mock(items=[pod]),
        Mock(items=[]),
    ]

    # CMS hasn't returned its filename on the first check.
    # The filename becomes available on the second check.
    read_name = Mock(
        side_effect=[
            None,
            "SerialUnknown_test.zip",
        ]
    )

    record_name = Mock()

    monkeypatch.setattr(
        collection_service,
        "read_cms_snapshot_name",
        read_name,
    )

    monkeypatch.setattr(
        collection_service,
        "record_pending_snapshot",
        record_name,
    )

    monkeypatch.setattr(
        collection_service,
        "sleep",
        lambda seconds: None,
    )

    collection_service.wait_for_cms_job_deleted(
        core_api,
        batch_api,
        "cms-diagnostics-test",
        capture_pending=True,
    )

    assert read_name.call_count == 2

    record_name.assert_called_once_with(
        "SerialUnknown_test.zip"
    )

def test_reconciliation_starts_after_job_deletion(
    monkeypatch, tmp_path
):
    from unittest.mock import Mock
    from app.cms import reconciliation_service

    events = []

    monkeypatch.setattr(
        collection_service,
        "ensure_no_cms_workers",
        lambda *args: None,
    )

    monkeypatch.setattr(
        collection_service,
        "submit_cms_job",
        lambda **kwargs: "cms-diagnostics-test",
    )

    monkeypatch.setattr(
        collection_service,
        "wait_for_cms_worker_pod",
        lambda *args, **kwargs: "cms-pod-test",
    )

    monkeypatch.setattr(
        collection_service,
        "wait_for_cms_archive",
        lambda *args, **kwargs: None,
    )

    monkeypatch.setattr(
        collection_service,
        "retrieve_cms_archive",
        lambda *args, **kwargs: tmp_path / "snapshot.zip",
    )

    monkeypatch.setattr(
        collection_service,
        "delete_cms_job",
        lambda *args, **kwargs: events.append("delete"),
    )

    monkeypatch.setattr(
        collection_service,
        "wait_for_cms_job_deleted",
        lambda *args, **kwargs: events.append("deleted"),
    )

    monkeypatch.setattr(
        reconciliation_service,
        "trigger_cms_reconciliation",
        lambda *args: events.append("reconcile"),
    )

    collection_service.collect_cms_job_archive(
        Mock(),
        Mock(),
        "2026-12-01T14:00:00.000",
        "2026-12-01T14:15:00.000",
        tmp_path / "snapshot.zip",
    )

    assert events == [
        "delete",
        "deleted",
        "reconcile",
    ]

def test_cleanup_warning_records_pending_snapshot(
    monkeypatch, tmp_path
):
    from unittest.mock import Mock
    from app.cms import reconciliation_service

    monkeypatch.setattr(
        collection_service,
        "ensure_no_cms_workers",
        Mock(),
    )
    monkeypatch.setattr(
        collection_service,
        "submit_cms_job",
        Mock(return_value="cms-test"),
    )
    monkeypatch.setattr(
        collection_service,
        "wait_for_cms_worker_pod",
        Mock(return_value="cms-pod-test"),
    )
    monkeypatch.setattr(
        collection_service,
        "wait_for_cms_archive",
        Mock(),
    )
    monkeypatch.setattr(
        collection_service,
        "retrieve_cms_archive",
        Mock(return_value=tmp_path / "snapshot.zip"),
    )
    monkeypatch.setattr(
        collection_service,
        "read_cms_cleanup_warnings",
        Mock(return_value=["CMS cleanup failed"]),
    )

    record_pending = Mock()

    monkeypatch.setattr(
        collection_service,
        "record_pending_cms_job_snapshots",
        record_pending,
    )
    monkeypatch.setattr(
        collection_service,
        "delete_cms_job",
        Mock(),
    )
    monkeypatch.setattr(
        collection_service,
        "wait_for_cms_job_deleted",
        Mock(),
    )
    monkeypatch.setattr(
        reconciliation_service,
        "trigger_cms_reconciliation",
        Mock(),
    )

    warnings = []

    result = collection_service.collect_cms_job_archive(
        Mock(),
        Mock(),
        "2026-12-01T14:00:00.000",
        "2026-12-01T14:15:00.000",
        tmp_path / "snapshot.zip",
        on_cleanup_warning=warnings.append,
    )

    assert result == tmp_path / "snapshot.zip"
    assert warnings == ["CMS cleanup failed"]
    record_pending.assert_called_once()

def test_confirmed_deletion_clears_pending_record(
    monkeypatch, tmp_path
):
    from unittest.mock import Mock

    from app.cms.pending_cleanup import (
        record_pending_snapshot,
        list_pending_snapshots,
    )

    monkeypatch.setenv("IOMT_WORK_DIR", str(tmp_path))

    filename = "SerialUnknown_test.zip"

    record_pending_snapshot(filename)

    core_api = Mock()

    core_api.read_namespaced_pod_log.return_value = (
        f"CMS_SNAPSHOT_NAMED:{filename}\n"
        f"CMS_SNAPSHOT_DELETED:{filename}\n"
    )

    # A confirmed deletion should not be treated
    # as an outstanding snapshot.
    result = collection_service.read_cms_snapshot_name(
        core_api,
        "cms-test-pod",
    )

    assert result is None
    assert list_pending_snapshots() == []

    # Checking the same worker again must not
    # recreate its pending-cleanup record.
    pod = Mock()
    pod.metadata.name = "cms-test-pod"

    core_api.list_namespaced_pod.return_value.items = [pod]

    collection_service.record_pending_cms_job_snapshots(
        core_api,
        "cms-test-job",
    )

    assert list_pending_snapshots() == []