from unittest.mock import Mock
from urllib.error import HTTPError

import pytest

from app.cms import cleanup_worker


def test_cleanup_worker_success(monkeypatch):
    filename = "SerialUnknown_test.zip"

    monkeypatch.setenv(
        "CMS_SNAPSHOT_FILENAME",
        filename,
    )

    fake_delete = Mock()

    monkeypatch.setattr(
        cleanup_worker,
        "delete_snapshot_with_retry",
        fake_delete,
    )

    result = cleanup_worker.main()

    assert result == 0
    fake_delete.assert_called_once_with(filename)


def test_cleanup_worker_failed_deletion(monkeypatch):
    filename = "SerialUnknown_test.zip"

    monkeypatch.setenv(
        "CMS_SNAPSHOT_FILENAME",
        filename,
    )

    def fake_delete(name):
        raise HTTPError(
            "http://cms",
            404,
            "Not Found",
            None,
            None,
        )

    monkeypatch.setattr(
        cleanup_worker,
        "delete_snapshot_with_retry",
        fake_delete,
    )

    with pytest.raises(HTTPError) as exc:
        cleanup_worker.main()

    assert exc.value.code == 404