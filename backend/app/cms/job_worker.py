"""CMS snapshot collection worker running inside Kubernetes."""

import os
import time
from pathlib import Path

from app.cms.service import collect_snapshot


def main() -> int:
    """Collect a CMS snapshot and expose it for retrieval."""

    # Read collection settings passed by the Kubernetes Job.
    start = os.environ["CMS_START_DATETIME"]
    end = os.environ["CMS_END_DATETIME"]

    output_dir = Path(
        os.getenv("CMS_ARTIFACT_DIR", "/artifacts")
    )

    grace_seconds = int(
        os.getenv("CMS_COLLECT_GRACE_SECONDS", "360")
    )

    if not 0 <= grace_seconds <= 360:
        raise ValueError("Invalid artifact retrieval grace period")

    output_dir.mkdir(parents=True, exist_ok=True)

    snapshot_path = output_dir / "snapshot.zip"

    # Reuse our existing CMS collection implementation.
    collect_snapshot(
        start_datetime=start,
        end_datetime=end,
        destination=snapshot_path,
    )

    # Signal to FastAPI that the snapshot is ready.
    (output_dir / ".done").touch()

    print(
        f"CMS snapshot ready: {snapshot_path}",
        flush=True,
    )

    # Keep the worker running while FastAPI retrieves the archive.
    time.sleep(grace_seconds)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())