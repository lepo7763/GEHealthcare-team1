from unittest.mock import Mock

import pytest
import io
import base64
import hashlib
import zipfile

from app.cms import archive_service
from app.cms.archive_service import (
    CmsCollectionError,
    wait_for_cms_worker_pod,
    wait_for_cms_archive,
)


def test_wait_for_cms_worker_pod():
    core_api = Mock()

    pod = Mock()
    pod.metadata.name = "cms-diagnostics-abc12-xyz"
    pod.status.phase = "Running"

    core_api.list_namespaced_pod.return_value.items = [pod]

    result = wait_for_cms_worker_pod(
        core_api,
        "cms-diagnostics-abc12",
    )

    assert result == "cms-diagnostics-abc12-xyz"

    core_api.list_namespaced_pod.assert_called_once_with(
        namespace="iomt-integration",
        label_selector=(
            "batch.kubernetes.io/job-name=cms-diagnostics-abc12"
        ),
        _request_timeout=10,
    )


def test_wait_for_cms_worker_pod_failed():
    core_api = Mock()

    pod = Mock()
    pod.metadata.name = "cms-worker-failed"
    pod.status.phase = "Failed"

    core_api.list_namespaced_pod.return_value.items = [pod]

    with pytest.raises(CmsCollectionError):
        wait_for_cms_worker_pod(
            core_api,
            "cms-diagnostics-test",
        )


def test_wait_for_cms_archive_ready(monkeypatch):
    core_api = Mock()

    pod = Mock()
    pod.status.phase = "Running"
    core_api.read_namespaced_pod.return_value = pod

    mock_stream = Mock(return_value="CMS_ARCHIVE_READY\n")

    monkeypatch.setattr(
        archive_service,
        "stream",
        mock_stream,
    )

    wait_for_cms_archive(
        core_api,
        "cms-worker-test",
    )

    mock_stream.assert_called_once()

    kwargs = mock_stream.call_args.kwargs

    assert kwargs["container"] == "cms-worker"
    assert mock_stream.call_args.args[2] == "iomt-integration"
    assert "/artifacts/snapshot.zip" in kwargs["command"][-1]


def test_wait_for_cms_archive_cancelled():
    core_api = Mock()

    def cancel():
        raise RuntimeError("Collection cancelled")

    with pytest.raises(RuntimeError, match="Collection cancelled"):
        wait_for_cms_archive(
            core_api,
            "cms-worker-test",
            check_cancelled=cancel,
        )

    core_api.read_namespaced_pod.assert_not_called()

def test_retrieve_cms_archive(tmp_path, monkeypatch):
    # Construct a small, valid CMS ZIP in memory.
    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("example.log", "CMS test data")

    payload = buffer.getvalue()
    expected_hash = hashlib.sha256(payload).hexdigest()

    def fake_exec(core_api, pod_name, command):
        # The metadata request has three command arguments.
        if command[0] == "sh":
            return f"{len(payload)}\n{expected_hash}\n"

        # Simulate Kubernetes returning one encoded chunk.
        offset = int(command[-2])
        length = int(command[-1])

        chunk = payload[offset:offset + length]

        return base64.b64encode(chunk).decode()

    monkeypatch.setattr(
        archive_service,
        "exec_cms_worker_command",
        fake_exec,
    )

    destination = tmp_path / "snapshot.zip"

    result = archive_service.retrieve_cms_archive(
        core_api=Mock(),
        pod_name="cms-worker-test",
        destination=destination,
        chunk_bytes=32,
    )

    assert result == destination
    assert destination.read_bytes() == payload

    with zipfile.ZipFile(result) as archive:
        assert archive.read("example.log") == b"CMS test data"

def test_retrieve_cms_archive_checksum_mismatch(
    tmp_path, monkeypatch
):
    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("example.log", "CMS test data")

    payload = buffer.getvalue()

    def fake_exec(core_api, pod_name, command):
        if command[0] == "sh":
            return f"{len(payload)}\n{'0' * 64}\n"

        offset = int(command[-2])
        length = int(command[-1])

        return base64.b64encode(
            payload[offset:offset + length]
        ).decode()

    monkeypatch.setattr(
        archive_service,
        "exec_cms_worker_command",
        fake_exec,
    )

    destination = tmp_path / "snapshot.zip"

    with pytest.raises(
        CmsCollectionError,
        match="checksum mismatch",
    ):
        archive_service.retrieve_cms_archive(
            Mock(),
            "cms-worker-test",
            destination,
            chunk_bytes=32,
        )

    assert not destination.exists()
    assert list(tmp_path.glob("*.partial")) == []

def test_retrieve_cms_archive_interrupted(
    tmp_path, monkeypatch
):
    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("example.log", "CMS test data")

    payload = buffer.getvalue()
    expected_hash = hashlib.sha256(payload).hexdigest()

    def fake_exec(core_api, pod_name, command):
        if command[0] == "sh":
            return f"{len(payload)}\n{expected_hash}\n"

        offset = int(command[-2])

        if offset >= 32:
            raise OSError("Kubernetes connection lost")

        return base64.b64encode(payload[:32]).decode()

    monkeypatch.setattr(
        archive_service,
        "exec_cms_worker_command",
        fake_exec,
    )

    destination = tmp_path / "snapshot.zip"

    with pytest.raises(
        OSError,
        match="Kubernetes connection lost",
    ):
        archive_service.retrieve_cms_archive(
            Mock(),
            "cms-worker-test",
            destination,
            chunk_bytes=32,
        )

    assert not destination.exists()
    assert list(tmp_path.glob("*.partial")) == []

def test_retrieve_cms_archive_cancelled(
    tmp_path, monkeypatch
):
    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("example.log", "CMS test data")

    payload = buffer.getvalue()
    expected_hash = hashlib.sha256(payload).hexdigest()

    downloaded_chunks = []
    checks = 0

    def fake_exec(core_api, pod_name, command):
        if command[0] == "sh":
            return f"{len(payload)}\n{expected_hash}\n"

        offset = int(command[-2])
        length = int(command[-1])
        downloaded_chunks.append(offset)

        return base64.b64encode(
            payload[offset:offset + length]
        ).decode()

    def check_cancelled():
        nonlocal checks
        checks += 1

        if checks == 3:
            raise RuntimeError("Collection cancelled")

    monkeypatch.setattr(
        archive_service,
        "exec_cms_worker_command",
        fake_exec,
    )

    destination = tmp_path / "snapshot.zip"

    with pytest.raises(
        RuntimeError,
        match="Collection cancelled",
    ):
        archive_service.retrieve_cms_archive(
            Mock(),
            "cms-worker-test",
            destination,
            chunk_bytes=32,
            check_cancelled=check_cancelled,
        )

    assert downloaded_chunks == [0]
    assert not destination.exists()
    assert list(tmp_path.glob("*.partial")) == []

def test_read_cms_cleanup_warnings(monkeypatch):
    core_api = Mock()

    fake_exec = Mock(
        return_value='["CMS cleanup failed: snapshot remains"]'
    )

    monkeypatch.setattr(
        archive_service,
        "exec_cms_worker_command",
        fake_exec,
    )

    warnings = archive_service.read_cms_cleanup_warnings(
        core_api,
        "cms-worker-test",
    )

    assert warnings == [
        "CMS cleanup failed: snapshot remains"
    ]

    fake_exec.assert_called_once()


def test_read_cms_cleanup_warnings_invalid_json(monkeypatch):
    monkeypatch.setattr(
        archive_service,
        "exec_cms_worker_command",
        Mock(return_value="invalid JSON"),
    )

    with pytest.raises(
        CmsCollectionError,
        match="Invalid CMS cleanup warning data",
    ):
        archive_service.read_cms_cleanup_warnings(
            Mock(),
            "cms-worker-test",
        )