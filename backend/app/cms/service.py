import time
import json
import os
import shutil
import re
import zipfile
import logging

from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
from typing import Callable
from urllib.error import HTTPError


DEFAULT_CMS_URL = (
    "http://axone-compute-management.compute.svc.cluster.local"
)


def get_cms_url():
    return os.getenv("CMS_API_URL", DEFAULT_CMS_URL).rstrip("/")


#performs equivalent of "curl "http://100.64.41.21/cms/sprsnap/list""
def list_snapshots():
    url = f"{get_cms_url()}/cms/sprsnap/list"

    request = Request(url, method="GET")

    with urlopen(request, timeout=15) as response:
        data = response.read()
        return json.loads(data) if data.strip() else []

def generate_snapshot(start_datetime: str, end_datetime: str) -> str:
    url = f"{get_cms_url()}/cms/sprsnap/generate"

    payload = {
        "startdatetime": start_datetime,
        "enddatetime": end_datetime,
    }

    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8")

def download_snapshot(filename: str, destination: Path, check_cancelled: Callable[[], None] | None = None,) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.zip", filename):
        raise ValueError("Invalid CMS snapshot filename")

    url = f"{get_cms_url()}/cms/sprsnap/download/{quote(filename, safe='')}"

    request = Request(url, method="GET")
    destination = Path(destination)

    try:
        with urlopen(request, timeout=60) as response:
            with destination.open("wb") as output:
                while True:
                    if check_cancelled:
                        check_cancelled()

                    chunk = response.read(1024 * 1024)

                    if not chunk:
                        break

                    output.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise

    return destination

def delete_snapshot(filename: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.zip", filename):
        raise ValueError("Invalid CMS snapshot filename")

    url = f"{get_cms_url()}/cms/sprsnap/delete/{quote(filename, safe='')}"

    request = Request(url, method="DELETE")

    with urlopen(request, timeout=30) as response:
        if response.status != 204:
            raise RuntimeError(
                f"Unexpected CMS deletion status: {response.status}"
            )

def delete_snapshot_with_retry(
    filename: str,
    timeout_seconds: int = 75,
    poll_interval: int = 3,
) -> None:
    """Retry deletion while a CMS snapshot is still being generated."""

    deadline = time.monotonic() + timeout_seconds

    while True:
        try:
            delete_snapshot(filename)
            return

        except HTTPError as exc:
            # Only retry 404: CMS may not have created the file yet.
            if exc.code != 404:
                raise

            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"CMS snapshot {filename} "
                    "never became available for deletion"
                ) from exc

            time.sleep(poll_interval)

def wait_for_snapshot(
    filename: str,
    timeout_seconds: int = 180,
    poll_interval: int = 3,
    check_cancelled: Callable[[], None] | None = None,
) -> None:

    deadline = time.monotonic() + timeout_seconds

    while time.monotonic() < deadline:

        if check_cancelled:
            check_cancelled()
        snapshots = list_snapshots()

        if filename in snapshots:
            return

        time.sleep(poll_interval)

    raise TimeoutError(
        f"CMS snapshot {filename} was not available "
        f"after {timeout_seconds} seconds"
    )

def collect_snapshot(
    start_datetime: str,
    end_datetime: str,
    destination: Path,
    on_cleanup_warning: Callable[[str], None] | None = None,
    check_cancelled: Callable[[], None] | None = None,
    on_snapshot_named: Callable[[str], None] | None = None,
    on_snapshot_deleted: Callable[[str], None] | None = None,
) -> Path:

    # 1. Request a new snapshot from CMS
    response = generate_snapshot(start_datetime, end_datetime)

    # 2. Extract the filename from the API response
    prefix = "Sprsnap generation request submitted successfully:"

    if not response.startswith(prefix):
        raise RuntimeError(f"Unexpected CMS response: {response}")

    filename = response[len(prefix):].strip()

    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.zip", filename):
        raise ValueError("Invalid snapshot filename returned by CMS")

    destination = Path(destination)

    def cleanup_server_snapshot(preserve_original_error=False, retry_seconds = 75,):
        try:
            delete_snapshot_with_retry(filename, timeout_seconds = retry_seconds)
            # Notify the worker only after CMS confirms deletion.
            if on_snapshot_deleted is not None:
                try:
                    on_snapshot_deleted(filename)
                except Exception:
                    logging.exception(
                        "Could not record deletion of CMS snapshot %s",
                        filename,
                    )
        except Exception as exc:
            logging.exception(
                "Failed to delete CMS snapshot: %s", filename
            )

            warning = (
                f"CMS cleanup failed for {filename}. "
                f"The server-side snapshot may still exist: {exc}"
            )

            if on_cleanup_warning is not None:
                try:
                    on_cleanup_warning(warning)
                except Exception:
                    logging.exception("Could not record CMS cleanup warning")
            elif not preserve_original_error:
                raise

    try:

        # Record the generated snapshot filename.
        if on_snapshot_named:
            on_snapshot_named(filename)

        # Always wait for the snapshot, whether cancellation
        # monitoring is enabled or not.
        if check_cancelled:
            check_cancelled()
            wait_for_snapshot(
                filename,
                check_cancelled=check_cancelled,
            )
        else:
            wait_for_snapshot(filename)

        # Download only after the snapshot becomes available.
        download_snapshot(filename, destination)
        

        # Verify the downloaded ZIP
        with zipfile.ZipFile(destination, "r") as archive:
            if check_cancelled:
                check_cancelled()

            bad_file = archive.testzip()

            if bad_file is not None:
                raise RuntimeError(
                    f"Corrupted file inside CMS snapshot: {bad_file}"
                )

    except Exception:
        # Remove any incomplete local download
        destination.unlink(missing_ok=True)

        # Attempt server-side cleanup without hiding the original error
        cleanup_server_snapshot(preserve_original_error=True, retry_seconds = 6)
        raise

    else:
        # Collection succeeded, so delete the server-side copy
        cleanup_server_snapshot()
        return destination
