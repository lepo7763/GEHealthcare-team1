"""CMS snapshot collection worker running inside Kubernetes."""
import json
import os
import time
from pathlib import Path
import signal
import threading

class CmsWorkerCancelled(RuntimeError):
    """Raised when Kubernetes requests worker termination"""

from app.cms.service import collect_snapshot


def main() -> int:
    """Collect a CMS snapshot and expose it for retrieval."""

    # Remember when Kubernetes asks this worker to terminate.
    stop_requested = threading.Event()

    def handle_sigterm(signum, frame):
        stop_requested.set()

    signal.signal(signal.SIGTERM, handle_sigterm)

    def check_cancelled():
        if stop_requested.is_set():
            raise CmsWorkerCancelled(
                "CMS worker termination requested"
            )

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

    def record_snapshot_name(filename: str) -> None:
        """Expose the snapshot name for later cleanup."""

        name_path = output_dir / "snapshot_name.txt"

        name_path.write_text(
            filename + "\n",
            encoding="utf-8",
        )

        print(
            f"CMS_SNAPSHOT_NAMED:{filename}",
            flush=True,
        )

    def record_snapshot_deleted(filename: str) -> None:
        """Report a confirmed server-side snapshot deletion."""

        print(
            f"CMS_SNAPSHOT_DELETED:{filename}",
            flush=True,
        )


    # Reuse our existing CMS collection implementation.
    # Preserve any server-side CMS cleanup warnings.
    cleanup_warnings = []


    try:
        collect_snapshot(
            start_datetime=start,
            end_datetime=end,
            destination=snapshot_path,
            on_cleanup_warning=cleanup_warnings.append,
            check_cancelled=check_cancelled,
            on_snapshot_named = record_snapshot_name,
            on_snapshot_deleted=record_snapshot_deleted,
        )
    except CmsWorkerCancelled:
        for warning in cleanup_warnings:
            print(warning, flush=True)

        print(
            "CMS worker cancelled; snapshot cleanup attempted",
            flush=True,
        )
        return 143

    # Save the warnings for FastAPI to retrieve.
    warnings_path = output_dir / "cleanup_warnings.json"

    warnings_path.write_text(
        json.dumps(cleanup_warnings),
        encoding="utf-8",
    )

    # Signal to FastAPI that the snapshot is ready.
    (output_dir / ".done").touch()

    print(
        f"CMS snapshot ready: {snapshot_path}",
        flush=True,
    )

    # Keep the worker running while FastAPI retrieves the archive.
    stop_requested.wait(grace_seconds)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())