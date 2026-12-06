"""Audit trail: who signed in, and every diagnostic collection they ran.

Events are kept in one JSON file, ``<work dir>/audit/audit_log.json`` (a list,
oldest first), rewritten atomically on every append so a crash never leaves a
half-written file. The zip produced by each collection is archived next to it
as ``<work dir>/audit/packages/<event id>.zip`` and kept for later download;
the regular package store (app.diagnostics.packages) only keeps the latest one.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from threading import Lock
from typing import Any, BinaryIO, Optional

from app.core.workdir import work_dir

_SUBDIR = "audit"
_LOG_NAME = "audit_log.json"
_PACKAGES = "packages"
_ID = re.compile(r"^[0-9a-f]{32}$")
_lock = Lock()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _log_path() -> str:
    return os.path.join(work_dir(_SUBDIR), _LOG_NAME)


def _read() -> list[dict]:
    try:
        with open(_log_path(), encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        # Keep the unreadable file for inspection instead of overwriting it.
        corrupt = _log_path()
        os.replace(corrupt, f"{corrupt}.corrupt-{uuid.uuid4().hex[:8]}")
        return []
    return data if isinstance(data, list) else []


def _write(events: list[dict]) -> None:
    directory = work_dir(_SUBDIR)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".audit-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(events, f, indent=2)
        os.replace(tmp, _log_path())
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def record(event_type: str, user: dict, **fields: Any) -> dict:
    """Append one event and return it (with its generated id and timestamp)."""
    event = {
        "id": uuid.uuid4().hex,
        "type": event_type,
        "timestamp": now_iso(),
        "user": user,
        **fields,
    }
    with _lock:
        events = _read()
        events.append(event)
        _write(events)
    return event


def update(event_id: str, **fields: Any) -> Optional[dict]:
    with _lock:
        events = _read()
        for event in events:
            if event.get("id") == event_id:
                event.update(fields)
                _write(events)
                return event
    return None


def list_events(event_type: Optional[str] = None) -> list[dict]:
    """All events, newest first."""
    with _lock:
        events = _read()
    if event_type:
        events = [e for e in events if e.get("type") == event_type]
    return list(reversed(events))


def get(event_id: str) -> Optional[dict]:
    if not _ID.match(event_id):
        return None
    with _lock:
        for event in _read():
            if event.get("id") == event_id:
                return event
    return None


def package_path(event_id: str) -> Optional[str]:
    if not _ID.match(event_id):
        return None
    path = os.path.join(work_dir(_SUBDIR, _PACKAGES), f"{event_id}.zip")
    return path if os.path.isfile(path) else None


def archive_file(event_id: str, source: str) -> str:
    """Keep a copy of the package at `source`. A hard link when possible, so a
    multi-GB package doesn't take twice the disk; the link survives the package
    store deleting its own copy."""
    target = os.path.join(work_dir(_SUBDIR, _PACKAGES), f"{event_id}.zip")
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)
    return target


def archive_stream(event_id: str, source: BinaryIO) -> str:
    """Copy an open, rewound package file; leaves it rewound for the caller."""
    target = os.path.join(work_dir(_SUBDIR, _PACKAGES), f"{event_id}.zip")
    with open(target, "wb") as out:
        shutil.copyfileobj(source, out, 1024 * 1024)
    source.seek(0)
    return target
