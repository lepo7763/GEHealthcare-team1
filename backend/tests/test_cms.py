import io
import json
import zipfile
import pytest
import gzip

from app.cms import service
from app.cms import collector
from app.log_collection.schemas import LogCollectionManifest
from app.diagnostics import service as diagnostics
from app.log_collection.progress import tracker
from app.log_collection.schemas import LogCollectionParams
from app.umf_rti.schemas import UmfRtiParams
from fastapi import FastAPI
from fastapi.testclient import TestClient
from unittest.mock import Mock
import app.log_collection.router as logs_router

def test_collect_snapshot_success(monkeypatch, tmp_path):
    filename = "SerialUnknown_test.zip"
    deleted_snapshots = []

    # Simulate CMS accepting a generation request
    monkeypatch.setattr(
        service,
        "generate_snapshot",
        lambda start, end: (
            f"Sprsnap generation request submitted successfully: {filename}"
        ),
    )

    # Simulate the snapshot becoming available
    monkeypatch.setattr(
        service,
        "wait_for_snapshot",
        lambda name: None,
    )

    # Simulate downloading a valid ZIP
    def fake_download(name, destination):
        with zipfile.ZipFile(destination, "w") as archive:
            archive.writestr("compute-pods.log", "Example CMS logs")

        return destination

    monkeypatch.setattr(service, "download_snapshot", fake_download)

    # Record which server-side snapshot gets deleted
    monkeypatch.setattr(
        service,
        "delete_snapshot",
        lambda name: deleted_snapshots.append(name),
    )

    destination = tmp_path / "cms-test.zip"

    result = service.collect_snapshot(
        "2026-11-19T00:00:00.000",
        "2026-11-19T00:05:00.000",
        destination,
    )

    assert result == destination
    assert destination.exists()
    assert zipfile.is_zipfile(destination)
    assert deleted_snapshots == [filename]

def test_collect_snapshot_download_failure(monkeypatch, tmp_path):
    filename = "SerialUnknown_test.zip"
    deleted_snapshots = []

    # Simulate successful snapshot generation
    monkeypatch.setattr(
        service,
        "generate_snapshot",
        lambda start, end: (
            f"Sprsnap generation request submitted successfully: {filename}"
        ),
    )

    # Simulate successful polling
    monkeypatch.setattr(
        service,
        "wait_for_snapshot",
        lambda name: None,
    )

    # Simulate a download that fails halfway through
    def fake_download(name, destination):
        destination.write_bytes(b"incomplete download")
        raise OSError("Simulated download failure")

    monkeypatch.setattr(service, "download_snapshot", fake_download)

    # Track server-side deletion
    monkeypatch.setattr(
        service,
        "delete_snapshot",
        lambda name: deleted_snapshots.append(name),
    )

    destination = tmp_path / "cms-test.zip"

    with pytest.raises(OSError, match="Simulated download failure"):
        service.collect_snapshot(
            "2026-11-19T00:00:00.000",
            "2026-11-19T00:05:00.000",
            destination,
        )

    # The incomplete local file should be removed
    assert not destination.exists()

    # The server-side snapshot should also be deleted
    assert deleted_snapshots == [filename]

def test_collect_snapshot_cleanup_failure(monkeypatch, tmp_path, caplog):
    filename = "SerialUnknown_test.zip"

    monkeypatch.setattr(
        service,
        "generate_snapshot",
        lambda start, end: (
            f"Sprsnap generation request submitted successfully: {filename}"
        ),
    )

    monkeypatch.setattr(
        service,
        "wait_for_snapshot",
        lambda name: None,
    )

    # Simulate an incomplete download
    def fake_download(name, destination):
        destination.write_bytes(b"incomplete download")
        raise OSError("Download failed")

    # Simulate the server refusing to delete the snapshot
    def fake_delete(name):
        raise OSError("CMS deletion failed")

    monkeypatch.setattr(service, "download_snapshot", fake_download)
    monkeypatch.setattr(service, "delete_snapshot", fake_delete)

    destination = tmp_path / "cms-test.zip"

    with pytest.raises(OSError, match="Download failed"):
        service.collect_snapshot(
            "2026-11-19T00:00:00.000",
            "2026-11-19T00:05:00.000",
            destination,
        )

    # The incomplete local ZIP should be removed
    assert not destination.exists()

    # The failed server-side cleanup should be logged
    assert "Failed to delete CMS snapshot" in caplog.text
    assert "CMS deletion failed" in caplog.text


def test_cms_added_to_diagnostic_zip(monkeypatch, tmp_path):
    # Simulate a successful CMS download
    def fake_collect(
    core_api,
    batch_api,
    start_datetime,
    end_datetime,
    destination,
    check_cancelled=None,
    on_cleanup_warning=None,
    ):
        with zipfile.ZipFile(destination, "w") as archive:
            archive.writestr(
                "compute-pods.log.gz",
                gzip.compress(b"Example CMS log data"),
            )
        return destination

    monkeypatch.setattr(
        collector,
        "collect_cms_job_archive",
        fake_collect,
    )

    manifest = LogCollectionManifest(
        timestamp_utc="2026-11-19T00:00:00Z",
        total_logs_collected=0,
    )

    output = tmp_path / "diagnostics.zip"

    # Build the final diagnostic ZIP
    with zipfile.ZipFile(output, "w") as zf:
        collector.collect_cms_into(
            zf,
            manifest,
            Mock(),
            Mock(),
            "2026-11-19T00:00:00.000",
            "2026-11-19T00:05:00.000",
        )

        zf.writestr(
            "manifest.json",
            manifest.model_dump_json(),
        )

        # Verify the final ZIP contains directly readable CMS logs
    with zipfile.ZipFile(output, "r") as zf:
        assert "cms/snapshot.zip" not in zf.namelist()

        assert zf.read("cms/logs/compute-pods.log") == (
            b"Example CMS log data"
        )

        manifest_data = json.loads(zf.read("manifest.json"))

        assert "cms/logs/compute-pods.log" in (
            manifest_data["collected_files"]
        )

        assert any(
            item["id"] == "cms" and item["status"] == "done"
            for item in manifest_data["services"]
        )


def test_cms_through_diagnostics_orchestrator(monkeypatch):
    start = "2026-11-19T00:00:00.000"
    end = "2026-11-19T00:05:00.000"
    received_times = []

    # Simulate the CMS service returning a valid ZIP
    def fake_collect(
    core_api,
    batch_api,
    start_datetime,
    end_datetime,
    destination,
    check_cancelled=None,
    on_cleanup_warning=None,
    ):
        received_times.append((start_datetime, end_datetime))

        with zipfile.ZipFile(destination, "w") as archive:
            archive.writestr(
                "compute-pods.log.gz",
                gzip.compress(b"Example CMS logs"),
            )

        return destination

    monkeypatch.setattr(
        collector,
        "collect_cms_job_archive",
        fake_collect,
    )

    tracker.reset()
    result = None

    try:
        # Request CMS through the real diagnostics orchestrator
        result = diagnostics.collect_diagnostics(
            core=None,
            batch=None,
            services=["cms"],
            log_params=LogCollectionParams(),
            umf_params=UmfRtiParams(),
            cms_start_datetime=start,
            cms_end_datetime=end,
        )

        # Inspect the resulting diagnostic ZIP
        with zipfile.ZipFile(result) as archive:
            assert "cms/logs/compute-pods.log" in archive.namelist()
            assert archive.read("cms/logs/compute-pods.log") == (
                b"Example CMS logs"
            )
            assert "cms/snapshot.zip" not in archive.namelist()

            manifest = json.loads(
                archive.read("manifest.json")
            )

            assert any(
                item["id"] == "cms" and item["status"] == "done"
                for item in manifest["services"]
            )

        # Confirm the correct time range reached the collector
        assert received_times == [(start, end)]

        # Confirm orchestration completed
        assert tracker.snapshot()["status"] == "done"

    finally:
        if result is not None:
            result.close()
        tracker.reset()


def test_cms_fastapi_endpoint(monkeypatch):
    received = {}

    def fake_collect_diagnostics(**kwargs):
        received.update(kwargs)

        # Simulate the final ZIP returned by the orchestrator
        output = io.BytesIO()

        with zipfile.ZipFile(output, "w") as archive:
            archive.writestr(
                "cms/snapshot.zip",
                b"Simulated CMS snapshot",
            )

        output.seek(0)
        return output

    monkeypatch.setattr(
        logs_router,
        "collect_diagnostics",
        fake_collect_diagnostics,
    )

    # Test only the diagnostics router, with mocked K8s clients
    app = FastAPI()
    app.include_router(logs_router.router)

    app.dependency_overrides[logs_router.get_core_v1_api] = lambda: None
    app.dependency_overrides[logs_router.get_batch_v1_api] = lambda: None

    logs_router.tracker.reset()

    try:
        with TestClient(app) as client:
            response = client.get(
                "/api/logs/zip",
                params={
                    "services": "cms",
                    "cms_start_datetime": "2026-11-19T00:00:00.000",
                    "cms_end_datetime": "2026-11-19T00:05:00.000",
                },
            )

        assert response.status_code == 200
        assert received["services"] == ["cms"]

        assert received["cms_start_datetime"] == (
            "2026-11-19T00:00:00.000"
        )
        assert received["cms_end_datetime"] == (
            "2026-11-19T00:05:00.000"
        )

        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert "cms/snapshot.zip" in archive.namelist()

    finally:
        logs_router.tracker.reset()

def test_cms_package_endpoint(monkeypatch, tmp_path):
    """Verify CMS works through the frontend's package download endpoint."""

    received = {}

    # Store test packages in pytest's temporary directory.
    monkeypatch.setenv("IOMT_WORK_DIR", str(tmp_path))

    def fake_collect_diagnostics(out=None, **kwargs):
        received.update(kwargs)

        # The /packages endpoint provides an open file to write into.
        assert out is not None

        with zipfile.ZipFile(out, "w") as archive:
            archive.writestr(
                "cms/snapshot.zip",
                b"Simulated CMS snapshot",
            )

        return out

    monkeypatch.setattr(
        logs_router,
        "collect_diagnostics",
        fake_collect_diagnostics,
    )

    app = FastAPI()
    app.include_router(logs_router.router)

    # Avoid contacting a real Kubernetes cluster.
    app.dependency_overrides[logs_router.get_core_v1_api] = lambda: None
    app.dependency_overrides[logs_router.get_batch_v1_api] = lambda: None

    logs_router.tracker.reset()

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/logs/packages",
                params={
                    "services": "cms",
                    "cms_start_datetime": "2026-11-19T00:00:00.000",
                    "cms_end_datetime": "2026-11-19T00:05:00.000",
                },
            )

            assert response.status_code == 200

            package = response.json()

            # Verify CMS received the selected configuration.
            assert received["services"] == ["cms"]
            assert received["cms_start_datetime"] == (
                "2026-11-19T00:00:00.000"
            )
            assert received["cms_end_datetime"] == (
                "2026-11-19T00:05:00.000"
            )

            # Verify the endpoint returned a downloadable package.
            assert package["id"]
            assert package["url"].startswith("/api/logs/packages/")
            assert package["size_bytes"] > 0

            # Download the package using the URL returned to the frontend.
            download = client.get(package["url"])

            assert download.status_code == 200

            # Verify that the downloaded ZIP contains the CMS snapshot.
            with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
                assert archive.read("cms/snapshot.zip") == (
                    b"Simulated CMS snapshot"
                )

    finally:
        logs_router.tracker.reset()


def test_cms_cleanup_warning_preserves_archive(monkeypatch, tmp_path):
    warning = "CMS cleanup failed: server-side snapshot may remain"

    def fake_collect(core_api,
        batch_api,
        start_datetime,
        end_datetime,
        destination,
        check_cancelled=None,
        on_cleanup_warning=None,
    ):
        # Simulate downloading a valid CMS archive
        with zipfile.ZipFile(destination, "w") as archive:
            archive.writestr(
                "compute-pods.log.gz",
                gzip.compress(b"Example CMS logs"),
            )

        # Simulate the server-side DELETE request failing
        if on_cleanup_warning is not None:
            on_cleanup_warning(warning)

        return destination

    monkeypatch.setattr(collector, "collect_cms_job_archive", fake_collect)

    manifest = LogCollectionManifest(
        timestamp_utc="2026-11-19T00:00:00Z",
        total_logs_collected=0,
    )

    output = tmp_path / "diagnostics.zip"

    with zipfile.ZipFile(output, "w") as zf:
        collector.collect_cms_into(
            zf,
            manifest,
            Mock(),
            Mock(),
            "2026-11-19T00:00:00.000",
            "2026-11-19T00:05:00.000",
        )

    # The valid CMS archive must still be included
    with zipfile.ZipFile(output) as zf:
        assert "cms/logs/compute-pods.log" in zf.namelist()
        assert zf.read("cms/logs/compute-pods.log") == (
            b"Example CMS logs"
        )

    # CMS collection should be marked successful
    cms_result = next(
        item for item in manifest.services if item.id == "cms"
    )
    assert cms_result.status == "done"

    # But the engineer must also see the cleanup warning
    assert warning in cms_result.error
    assert any(
        warning in item.reason
        for item in manifest.errors
        if item.service == "cms"
    )

def test_cms_logs_extracted_into_diagnostic_zip(
    monkeypatch, tmp_path
):
    import gzip

    def fake_collect(
        core_api,
        batch_api,
        start_datetime,
        end_datetime,
        destination,
        check_cancelled=None,
        on_cleanup_warning=None,
    ):
        with zipfile.ZipFile(destination, "w") as archive:
            archive.writestr(
                "compute-pods.log.gz",
                gzip.compress(b"Example CMS log data\n"),
            )

        return destination

    monkeypatch.setattr(
        collector,
        "collect_cms_job_archive",
        fake_collect,
    )

    manifest = LogCollectionManifest(
        timestamp_utc="2026-11-19T00:00:00Z",
        total_logs_collected=0,
    )

    output = tmp_path / "diagnostics.zip"

    with zipfile.ZipFile(output, "w") as archive:
        collector.collect_cms_into(
            archive,
            manifest,
            Mock(),
            Mock(),
            "2026-11-19T00:00:00.000",
            "2026-11-19T00:05:00.000",
        )

    with zipfile.ZipFile(output) as archive:
        assert "cms/logs/compute-pods.log" in archive.namelist()

        assert archive.read(
            "cms/logs/compute-pods.log"
        ) == b"Example CMS log data\n"

        assert "cms/snapshot.zip" not in archive.namelist()

    assert "cms/logs/compute-pods.log" in manifest.collected_files

def test_cms_rejects_unsafe_archive_path(monkeypatch, tmp_path):
    def fake_collect(
        core_api,
        batch_api,
        start_datetime,
        end_datetime,
        destination,
        check_cancelled=None,
        on_cleanup_warning=None,
    ):
        with zipfile.ZipFile(destination, "w") as archive:
            archive.writestr(
                "../outside.log.gz",
                gzip.compress(b"Unsafe log data"),
            )
        return destination

    monkeypatch.setattr(collector, "collect_cms_job_archive", fake_collect)

    manifest = LogCollectionManifest(
        timestamp_utc="2026-11-19T00:00:00Z",
        total_logs_collected=0,
    )

    output = tmp_path / "diagnostics.zip"

    with zipfile.ZipFile(output, "w") as archive:
        collector.collect_cms_into(
            archive,
            manifest,
            Mock(),
            Mock(),
            "2026-11-19T00:00:00.000",
            "2026-11-19T00:05:00.000",
        )

    with zipfile.ZipFile(output) as archive:
        assert not any(
            name.startswith("cms/logs/")
            for name in archive.namelist()
        )

    assert manifest.services[0].status == "error"
    assert "Unsafe CMS archive path" in manifest.errors[0].reason

def test_cms_rejects_oversized_log(monkeypatch, tmp_path):
    monkeypatch.setattr(
        collector,
        "MAX_CMS_FILE_BYTES",
        16,
    )

    def fake_collect(core_api,
        batch_api,
        start_datetime,
        end_datetime,
        destination,
        check_cancelled=None,
        on_cleanup_warning=None,
        ):

        with zipfile.ZipFile(destination, "w") as archive:
            archive.writestr(
                "large.log.gz",
                gzip.compress(b"x" * 100),
            )
        return destination

    monkeypatch.setattr(collector, "collect_cms_job_archive", fake_collect)

    manifest = LogCollectionManifest(
        timestamp_utc="2026-11-19T00:00:00Z",
        total_logs_collected=0,
    )

    output = tmp_path / "diagnostics.zip"

    with zipfile.ZipFile(output, "w") as archive:
        collector.collect_cms_into(
            archive,
            manifest,
            Mock(),
            Mock(),
            "2026-11-19T00:00:00.000",
            "2026-11-19T00:05:00.000",
        )

    with zipfile.ZipFile(output) as archive:
        assert "cms/logs/large.log" not in archive.namelist()

    assert manifest.services[0].status == "error"
    assert "file size limit" in manifest.errors[0].reason

def test_cms_collector_uses_kubernetes_job(monkeypatch, tmp_path):
    received = {}

    def fake_collect_job(
        core_api,
        batch_api,
        start_datetime,
        end_datetime,
        destination,
        check_cancelled=None,
        on_cleanup_warning=None,
    ):
        received["core"] = core_api
        received["batch"] = batch_api
        received["start"] = start_datetime
        received["end"] = end_datetime
        received["cancel"] = check_cancelled

        with zipfile.ZipFile(destination, "w") as archive:
            archive.writestr(
                "compute-pods.log.gz",
                gzip.compress(b"CMS collected through Job"),
            )

        return destination

    monkeypatch.setattr(
        collector,
        "collect_cms_job_archive",
        fake_collect_job,
    )

    core = Mock()
    batch = Mock()

    manifest = LogCollectionManifest(
        timestamp_utc="2026-12-01T00:00:00Z",
        total_logs_collected=0,
    )

    output = tmp_path / "diagnostics.zip"

    with zipfile.ZipFile(output, "w") as archive:
        collector.collect_cms_into(
            archive,
            manifest,
            core,
            batch,
            "2026-12-01T14:00:00.000",
            "2026-12-01T14:15:00.000",
        )

    with zipfile.ZipFile(output) as archive:
        assert archive.read(
            "cms/logs/compute-pods.log"
        ) == b"CMS collected through Job"

    assert received["core"] is core
    assert received["batch"] is batch
    assert received["start"] == "2026-12-01T14:00:00.000"
    assert received["end"] == "2026-12-01T14:15:00.000"
    assert received["cancel"] is not None
    assert manifest.services[0].status == "done"

def test_cms_cancellation_deletes_server_snapshot(
    monkeypatch, tmp_path
):
    filename = "SerialUnknown_cancelled.zip"
    deleted = []

    monkeypatch.setattr(
        service,
        "generate_snapshot",
        lambda start, end: (
            "Sprsnap generation request submitted "
            f"successfully:{filename}"
        ),
    )

    monkeypatch.setattr(
        service,
        "delete_snapshot",
        lambda name: deleted.append(name),
    )

    def cancel():
        raise RuntimeError("CMS collection cancelled")

    with pytest.raises(RuntimeError, match="cancelled"):
        service.collect_snapshot(
            "2026-12-01T14:00:00.000",
            "2026-12-01T16:00:00.000",
            tmp_path / "snapshot.zip",
            check_cancelled=cancel,
        )

    assert deleted == [filename]
    assert not (tmp_path / "snapshot.zip").exists()

def test_delete_snapshot_retries_404(monkeypatch):
    from urllib.error import HTTPError

    attempts = []

    def fake_delete(filename):
        attempts.append(filename)

        if len(attempts) == 1:
            raise HTTPError(
                "http://cms",
                404,
                "Not Found",
                None,
                None,
            )

    monkeypatch.setattr(
        service,
        "delete_snapshot",
        fake_delete,
    )

    monkeypatch.setattr(
        service.time,
        "sleep",
        lambda seconds: None,
    )

    service.delete_snapshot_with_retry(
        "test-snapshot.zip",
    )

    assert attempts == [
        "test-snapshot.zip",
        "test-snapshot.zip",
    ]

def test_cms_records_snapshot_name_before_cancellation(
    monkeypatch, tmp_path
):
    filename = "SerialUnknown_cancelled.zip"

    recorded_names = []
    deleted_names = []

    monkeypatch.setattr(
        service,
        "generate_snapshot",
        lambda start, end: (
            "Sprsnap generation request submitted "
            f"successfully:{filename}"
        ),
    )

    monkeypatch.setattr(
        service,
        "delete_snapshot",
        lambda name: deleted_names.append(name),
    )

    def cancel():
        raise RuntimeError("CMS collection cancelled")

    with pytest.raises(RuntimeError, match="cancelled"):
        service.collect_snapshot(
            "2026-12-01T14:00:00.000",
            "2026-12-01T16:00:00.000",
            tmp_path / "snapshot.zip",
            check_cancelled=cancel,
            on_snapshot_named=recorded_names.append,
        )

    assert recorded_names == [filename]
    assert deleted_names == [filename]

def test_snapshot_named_before_wait(monkeypatch, tmp_path):
    events = []

    filename = "SerialUnknown_test.zip"

    monkeypatch.setattr(
        service,
        "generate_snapshot",
        lambda start, end: (
            "Sprsnap generation request submitted successfully:"
            + filename
        ),
    )

    def fake_wait(filename, **kwargs):
        events.append("wait")
        raise RuntimeError("Collection cancelled")

    monkeypatch.setattr(
        service,
        "wait_for_snapshot",
        fake_wait,
    )

    cleanup = Mock()

    monkeypatch.setattr(
        service,
        "delete_snapshot_with_retry",
        cleanup,
    )

    with pytest.raises(RuntimeError, match="cancelled"):
        service.collect_snapshot(
            "2026-12-01T14:00:00.000",
            "2026-12-01T14:15:00.000",
            tmp_path / "snapshot.zip",
            on_snapshot_named=lambda name: events.append(
                "named"
            ),
        )

    assert events == ["named", "wait"]

    cleanup.assert_called_once_with(
        filename,
        timeout_seconds=6,
    )