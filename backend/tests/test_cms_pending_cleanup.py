import pytest

from app.cms.pending_cleanup import (
    record_pending_snapshot,
    list_pending_snapshots,
    remove_pending_snapshot,
)


def test_pending_snapshot_persists(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IOMT_WORK_DIR",
        str(tmp_path),
    )

    filename = "SerialUnknown_test.zip"

    record_path = record_pending_snapshot(filename)

    assert record_path.exists()

    # Verify the filename can be recovered later.
    assert list_pending_snapshots() == [filename]

    # Simulate successful server-side cleanup.
    remove_pending_snapshot(filename)

    assert list_pending_snapshots() == []
    assert not record_path.exists()


def test_reject_invalid_snapshot_name(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "IOMT_WORK_DIR",
        str(tmp_path),
    )

    with pytest.raises(
        ValueError,
        match="Invalid CMS snapshot filename",
    ):
        record_pending_snapshot("../other-file.txt")