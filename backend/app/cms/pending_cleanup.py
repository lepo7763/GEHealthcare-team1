"""Persist CMS snapshots that may require later cleanup."""

import json
import os
import re
import tempfile

from datetime import datetime, timezone
from pathlib import Path

from app.core.workdir import work_dir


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

    record = {
        "filename": filename,
        "recorded_at": datetime.now(
            timezone.utc
        ).isoformat(),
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

        os.replace(temporary_path, destination)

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


def remove_pending_snapshot(filename: str) -> None:
    """Remove a record after cleanup has been verified."""

    validate_snapshot_name(filename)

    path = cleanup_directory() / f"{filename}.json"
    path.unlink(missing_ok=True)