import pytest

from app.cms.pending_cleanup import (
    record_pending_snapshot,
    list_pending_snapshots,
    remove_pending_snapshot,
    list_pending_snapshots_for_retry,
    mark_cleanup_attempt,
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

def test_pending_cleanup_rotates_after_attempt(tmp_path, monkeypatch):
    monkeypatch.setenv("IOMT_WORK_DIR", str(tmp_path))

    first = "SerialUnknown_first.zip"
    second = "SerialUnknown_second.zip"

    first_path = record_pending_snapshot(first)
    second_path = record_pending_snapshot(second)

    import os

    # Give the records deterministic initial ordering.
    os.utime(first_path, ns=(1_000_000_000, 1_000_000_000))
    os.utime(second_path, ns=(2_000_000_000, 2_000_000_000))

    assert list_pending_snapshots_for_retry() == [first, second]

    # After attempting the first snapshot, prioritize the second.
    mark_cleanup_attempt(first)

    assert list_pending_snapshots_for_retry() == [second, first]

    # Neither pending record should be discarded.
    assert set(list_pending_snapshots()) == {first, second}

def test_recording_existing_snapshot_preserves_timestamp(
    tmp_path, monkeypatch
):
    import os

    monkeypatch.setenv("IOMT_WORK_DIR", str(tmp_path))

    filename = "SerialUnknown_test.zip"

    path = record_pending_snapshot(filename)

    # Simulate an earlier cleanup attempt.
    original_time = 1_000_000_000
    os.utime(
        path,
        ns=(original_time, original_time),
    )

    original_contents = path.read_text()

    # Recording the same snapshot again must not reset its state.
    record_pending_snapshot(filename)

    assert path.stat().st_mtime_ns == original_time
    assert path.read_text() == original_contents
    assert list_pending_snapshots() == [filename]

def test_cleanup_stops_after_three_attempts(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("IOMT_WORK_DIR", str(tmp_path))

    filename = "SerialUnknown_test.zip"
    record_pending_snapshot(filename)

    for _ in range(3):
        assert filename in list_pending_snapshots_for_retry()
        mark_cleanup_attempt(filename)

    # No more automatic retries.
    assert filename not in list_pending_snapshots_for_retry()

    # Preserve the unresolved snapshot for investigation.
    assert filename in list_pending_snapshots()