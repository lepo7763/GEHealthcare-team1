from unittest.mock import Mock

from app.cms import reconciliation_service as reconciliation
from app.cms.pending_cleanup import (
    record_pending_snapshot,
    list_pending_snapshots,
)


def test_cleanup_job_completes(monkeypatch):
    batch_api = Mock()

    batch_api.read_namespaced_job_status.side_effect = [
        Mock(
            status=Mock(
                succeeded=None,
                failed=None,
                conditions=[],
            )
        ),
        Mock(
            status=Mock(
                succeeded=1,
                failed=None,
                conditions=[],
            )
        ),
    ]

    monkeypatch.setattr(
        reconciliation,
        "sleep",
        lambda seconds: None,
    )

    reconciliation.wait_for_cms_cleanup_job(
        batch_api,
        "cms-snapshot-cleanup-test",
    )

    assert batch_api.read_namespaced_job_status.call_count == 2


def test_cleanup_job_failure():
    batch_api = Mock()

    batch_api.read_namespaced_job_status.return_value.status = Mock(
        succeeded=None,
        failed=1,
        conditions=[],
    )

    import pytest

    with pytest.raises(
        reconciliation.CmsCleanupError,
        match="failed",
    ):
        reconciliation.wait_for_cms_cleanup_job(
            batch_api,
            "cms-snapshot-cleanup-test",
        )


def test_reconciliation_removes_successful_record(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("IOMT_WORK_DIR", str(tmp_path))

    filename = "SerialUnknown_test.zip"
    record_pending_snapshot(filename)

    submit = Mock(return_value="cms-cleanup-test")
    delete = Mock()

    monkeypatch.setattr(
        reconciliation,
        "submit_cms_cleanup_job",
        submit,
    )
    monkeypatch.setattr(
        reconciliation,
        "wait_for_cms_cleanup_job",
        Mock(),
    )
    monkeypatch.setattr(
        reconciliation,
        "delete_cms_job",
        delete,
    )
    monkeypatch.setattr(
        reconciliation,
        "wait_for_cms_job_deleted",
        Mock(),
    )

    results = reconciliation.reconcile_pending_cms_snapshots(
        Mock(),
        Mock(),
    )

    assert results[filename] == "deleted"
    assert list_pending_snapshots() == []

    submit.assert_called_once()
    delete.assert_called_once()


def test_reconciliation_preserves_failed_record(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("IOMT_WORK_DIR", str(tmp_path))

    filename = "SerialUnknown_test.zip"
    record_pending_snapshot(filename)

    monkeypatch.setattr(
        reconciliation,
        "submit_cms_cleanup_job",
        Mock(return_value="cms-cleanup-test"),
    )

    monkeypatch.setattr(
        reconciliation,
        "wait_for_cms_cleanup_job",
        Mock(
            side_effect=reconciliation.CmsCleanupError(
                "CMS deletion failed"
            )
        ),
    )

    delete = Mock()

    monkeypatch.setattr(
        reconciliation,
        "delete_cms_job",
        delete,
    )
    monkeypatch.setattr(
        reconciliation,
        "wait_for_cms_job_deleted",
        Mock(),
    )

    results = reconciliation.reconcile_pending_cms_snapshots(
        Mock(),
        Mock(),
    )

    assert "pending" in results[filename]
    assert list_pending_snapshots() == [filename]

    # Kubernetes cleanup still runs after CMS deletion fails.
    delete.assert_called_once()

def test_trigger_skips_when_no_snapshots(monkeypatch):
    monkeypatch.setattr(
        reconciliation,
        "list_pending_snapshots_for_retry",
        lambda: [],
    )

    assert reconciliation.trigger_cms_reconciliation(
        Mock(),
        Mock(),
    ) is False

def test_trigger_does_not_start_overlapping_cleanup(
    monkeypatch,
):
    from threading import Event

    started = Event()
    release = Event()

    pending = ["SerialUnknown_test.zip"]

    monkeypatch.setattr(
        reconciliation,
        "list_pending_snapshots_for_retry",
        lambda: pending.copy(),
    )

    def fake_reconcile(core_api, batch_api):
        started.set()
        release.wait(timeout=3)
        pending.clear()

    monkeypatch.setattr(
        reconciliation,
        "reconcile_pending_cms_snapshots",
        fake_reconcile,
    )

    try:
        assert reconciliation.trigger_cms_reconciliation(
            Mock(),
            Mock(),
        ) is True

        assert started.wait(timeout=2)

        # The first reconciliation is still running.
        assert reconciliation.trigger_cms_reconciliation(
            Mock(),
            Mock(),
        ) is False

    finally:
        release.set()
        acquired = reconciliation._reconciliation_lock.acquire(
            timeout=4
        )
        if acquired:
            reconciliation._reconciliation_lock.release()

        assert acquired, "CMS reconciliation thread did not finish"

def test_reconciliation_releases_lock_before_scheduling_retry(
    monkeypatch,
):
    from threading import Event

    retry_scheduled = Event()

    monkeypatch.setattr(
        reconciliation,
        "list_pending_snapshots_for_retry",
        lambda: ["SerialUnknown_test.zip"],
    )

    monkeypatch.setattr(
        reconciliation,
        "reconcile_pending_cms_snapshots",
        lambda core_api, batch_api: None,
    )

    monkeypatch.setattr(
        reconciliation,
        "schedule_cms_reconciliation_retry",
        lambda core_api, batch_api: retry_scheduled.set(),
    )

    assert reconciliation.trigger_cms_reconciliation(
        Mock(), Mock()
    ) is True

    assert retry_scheduled.wait(timeout=2)

    # Scheduling a retry must not keep the worker lock held.
    acquired = reconciliation._reconciliation_lock.acquire(
        timeout=2
    )

    try:
        assert acquired
    finally:
        if acquired:
            reconciliation._reconciliation_lock.release()