import os

import pytest

# Tests that enter `with TestClient(app)` run startup hooks; keep the
# resource-usage sampler from polling a real cluster during the suite.
os.environ.setdefault("RESOURCE_USAGE_AUTOSTART", "0")


@pytest.fixture(autouse=True)
def _isolated_work_dir(tmp_path, monkeypatch):
    """Packages and the audit log go to a per-test directory, never ~/.cache."""
    monkeypatch.setenv("IOMT_WORK_DIR", str(tmp_path / "work"))
