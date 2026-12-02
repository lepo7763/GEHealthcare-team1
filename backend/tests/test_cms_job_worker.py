import json
import zipfile

from app.cms import job_worker


def test_worker_records_cleanup_warning(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "CMS_START_DATETIME",
        "2026-12-01T14:00:00.000",
    )
    monkeypatch.setenv(
        "CMS_END_DATETIME",
        "2026-12-01T14:15:00.000",
    )
    monkeypatch.setenv(
        "CMS_ARTIFACT_DIR",
        str(tmp_path),
    )
    monkeypatch.setenv(
        "CMS_COLLECT_GRACE_SECONDS",
        "0",
    )

    warning = "CMS cleanup failed: server snapshot remains"

    def fake_collect_snapshot(
        start_datetime,
        end_datetime,
        destination,
        on_cleanup_warning=None,
        check_cancelled = None,
        on_snapshot_named = None,
        on_snapshot_deleted = None,
    ):
        with zipfile.ZipFile(destination, "w") as archive:
            archive.writestr("example.log", "CMS test data")

        on_cleanup_warning(warning)

        return destination

    monkeypatch.setattr(
        job_worker,
        "collect_snapshot",
        fake_collect_snapshot,
    )

    assert job_worker.main() == 0

    warnings_path = tmp_path / "cleanup_warnings.json"

    assert warnings_path.exists()

    assert json.loads(
        warnings_path.read_text(encoding="utf-8")
    ) == [warning]

    assert (tmp_path / "snapshot.zip").exists()
    assert (tmp_path / ".done").exists()