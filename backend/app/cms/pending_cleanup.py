"""Persist CMS snapshots that may require later cleanup."""

import json
import os
import re
import tempfile

from datetime import datetime, timezone
from pathlib import Path

from app.core.workdir import work_dir

MAX_CLEANUP_ATTEMPTS = 3

def cleanup_directory() -> Path:
    """Return the persistent CMS cleanup directory."""
    return Path(work_dir("cms", "pending-cleanup"))


def validate_snapshot_name(filename: str) -> None:
    """Accept only safe CMS snapshot filenames."""

    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.zip", filename):
        raise ValueError("Invalid CMS snapshot filename")


def record_pending_snapshot(filename: str) -> Path:
    """Save a snapshot name for future cleanup."""

    validate_snapshot_name(filename)

    directory = cleanup_directory()
    destination = directory / f"{filename}.json"
    
    # Preserve an existing record and its cleanup-attempt timestamp.
    if destination.exists():
        return destination

    record = {
        "filename": filename,
        "recorded_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "cleanup_attempts": 0,
    }

    temporary_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(record, temporary)

        try:
            # Create the record only if it does not already exist.
            # Unlike os.replace(), this preserves an existing record.
            os.link(temporary_path, destination)
        except FileExistsError:
            # Another thread may have recorded the snapshot first.
            pass

    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

    return destination


def list_pending_snapshots() -> list[str]:
    """Return snapshot names awaiting cleanup."""

    directory = cleanup_directory()
    filenames = []

    for path in directory.glob("*.zip.json"):
        filename = path.name[:-5]

        validate_snapshot_name(filename)
        filenames.append(filename)

    return sorted(filenames)

def list_pending_snapshots_for_retry() -> list[str]:
    """Return pending snapshots that still have cleanup attempts left."""

    directory = cleanup_directory()
    eligible = []

    for filename in list_pending_snapshots():
        path = directory / f"{filename}.json"

        record = json.loads(
            path.read_text(encoding="utf-8")
        )

        attempts = int(record.get("cleanup_attempts", 0))

        if attempts < MAX_CLEANUP_ATTEMPTS:
            eligible.append(filename)

    # Attempt snapshots with the oldest last-attempt time first.
    return sorted(
        eligible,
        key=lambda filename: (
            (directory / f"{filename}.json").stat().st_mtime_ns,
            filename,
        ),
    )


def mark_cleanup_attempt(filename: str) -> None:
    """Persist the number of cleanup Jobs started for this snapshot."""

    validate_snapshot_name(filename)

    path = cleanup_directory() / f"{filename}.json"

    record = json.loads(
        path.read_text(encoding="utf-8")
    )

    record["cleanup_attempts"] = (
        int(record.get("cleanup_attempts", 0)) + 1
    )

    temporary_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(record, temporary)

        os.replace(temporary_path, path)

    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def remove_pending_snapshot(filename: str) -> None:
    """Remove a record after cleanup has been verified."""

    validate_snapshot_name(filename)

    path = cleanup_directory() / f"{filename}.json"
    path.unlink(missing_ok=True)