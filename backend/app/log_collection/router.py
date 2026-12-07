import io
import json
import os
import re
import time
import zipfile
from datetime import datetime, timezone
from typing import List, Literal, Optional

from app.audit import store as audit_store
from app.audit.router import audit_user
from app.core.k8s_client import get_batch_v1_api, get_core_v1_api
from app.core_dumps.schemas import CoreDumpParams
from app.diagnostics import packages
from app.diagnostics.service import (
    CollectionCancelledError,
    CollectionInProgressError,
    collect_diagnostics,
)
from app.prometheus.schemas import PrometheusParams
from app.log_collection.progress import tracker
from app.log_collection.schemas import CollectionProgressResponse, LogCollectionParams
from app.network_diagnostics.schemas import NetshootCollectionParams
from app.log_collection.schemas import (
    CollectionProgressResponse,
    LogCollectionParams,
    PackageResponse,
)
from app.log_collection.service import ClusterUnreachableError
from app.log_export.schemas import AxoneLogParams
from app.log_export.service import ExportError, validate_axone_params
from app.umf_rti.schemas import UmfRtiParams
from app.umf_rti.service import UmfRtiPrerequisiteError
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response, StreamingResponse

from kubernetes import client

router = APIRouter(prefix="/api/logs", tags=["Diagnostics"])


def _stream_and_close(temp_file, chunk_size: int = 64 * 1024):
    try:
        while chunk := temp_file.read(chunk_size):
            yield chunk
    finally:
        temp_file.close()


@router.get("/progress", response_model=CollectionProgressResponse)
def get_collection_progress() -> dict:
    """Snapshot of the current/last collection, polled by the UI."""
    return tracker.snapshot()


@router.post("/cancel")
def cancel_collection() -> dict:
    """Stop the running collection and wait until its collector Jobs are cleaned up.

    Returns once nothing is running, so the caller can start a new collection
    straight away. ``cancelled`` is False when nothing was running.
    """
    cancelled = tracker.request_cancel()
    if cancelled:
        deadline = time.monotonic() + 30
        while tracker.running and time.monotonic() < deadline:
            time.sleep(0.1)
    return {"cancelled": cancelled, "running": tracker.running}


def collection_request(
    services: List[
        Literal[
            "container-logs", "umf-rti", "axone-logs", "core-dumps", "firewall", "prometheus", "netshoot", "cms"
        ]
    ] = Query(
        default=["container-logs"],
        description=(
            "Repeat for each service: services=container-logs&services=umf-rti"
            "&services=axone-logs&services=core-dumps&services=firewall"
            "&services=prometheus."
            " At least one service is required."
        ),
    ),
    log_params: LogCollectionParams = Depends(),
    umf_params: UmfRtiParams = Depends(),
    netshoot_params: NetshootCollectionParams = Depends(),
    cms_start_datetime: Optional[str] = Query(
        default=None,
        description="CMS start time in UTC (YYYY-MM-DDTHH:MM:SS.mmm)",
    ),
    cms_end_datetime: Optional[str] = Query(
        default=None,
        description="CMS end time in UTC (YYYY-MM-DDTHH:MM:SS.mmm)",
    ),
    axone_params: AxoneLogParams = Depends(),
    core_since: Optional[datetime] = Query(
        default=None, description="Core dumps: only cores dumped at/after this time."
    ),
    core_until: Optional[datetime] = Query(
        default=None, description="Core dumps: only cores dumped at/before this time."
    ),
    core_process: List[str] = Query(
        default=[], description="Core dumps: process name(s) to include (repeatable)."
    ),
    prom_since: Optional[datetime] = Query(
        default=None, description="Prometheus: only TSDB blocks with data at/after this time."
    ),
    prom_until: Optional[datetime] = Query(
        default=None, description="Prometheus: only TSDB blocks with data at/before this time."
    ),
) -> dict:
    """The query parameters shared by /zip and /packages, as collect_diagnostics kwargs."""
    return dict(
        services=list(services),
        log_params=log_params,
        umf_params=umf_params,
        netshoot_params=netshoot_params,
        axone_params=axone_params,
        cms_start_datetime=cms_start_datetime,
        cms_end_datetime=cms_end_datetime,
        core_dump_params=CoreDumpParams(
            since=core_since,
            until=core_until,
            processes=core_process,
        ),
        prometheus_params=PrometheusParams(
            since=prom_since,
            until=prom_until,
        ),
    )


def _collect(request: dict, core, batch, out=None):
    """Run collect_diagnostics, mapping its errors to HTTP status codes."""

    if tracker.running:
        raise HTTPException(
            status_code=409,
            detail="A diagnostic collection is already in progress.",
        )

    if not request["services"]:
        raise HTTPException(
            status_code=422,
            detail="Select at least one diagnostic service.",
        )

    # Validate CMS timestamps only when CMS is selected.
    if "cms" in request["services"]:
        cms_start_datetime = request["cms_start_datetime"]
        cms_end_datetime = request["cms_end_datetime"]

        pattern = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}"

        if not cms_start_datetime or not cms_end_datetime:
            raise HTTPException(
                status_code=422,
                detail="CMS requires start and end timestamps.",
            )

        if not (
            re.fullmatch(pattern, cms_start_datetime)
            and re.fullmatch(pattern, cms_end_datetime)
        ):
            raise HTTPException(
                status_code=422,
                detail="CMS timestamps must use YYYY-MM-DDTHH:MM:SS.mmm.",
            )

        try:
            start = datetime.strptime(
                cms_start_datetime, "%Y-%m-%dT%H:%M:%S.%f"
            )
            end = datetime.strptime(
                cms_end_datetime, "%Y-%m-%dT%H:%M:%S.%f"
            )
        except ValueError:
            raise HTTPException(
                status_code=422,
                detail="Invalid CMS date or time.",
            )

        if start >= end:
            raise HTTPException(
                status_code=422,
                detail="CMS end time must be after start time.",
            )

    # Validate Axone filters only when Axone is selected.
    if "axone-logs" in request["services"]:
        try:
            validate_axone_params(request["axone_params"])
        except ExportError as e:
            raise HTTPException(status_code=422, detail=e.detail)

    # Run the diagnostic collection.
    try:
        return collect_diagnostics(
            core=core,
            batch=batch,
            out=out,
            **request
        )
    except CollectionCancelledError as e:
        raise HTTPException(status_code=499, detail=str(e))
    except CollectionInProgressError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ClusterUnreachableError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except UmfRtiPrerequisiteError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except ExportError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


# Which request entries hold each service's parameters, for the audit record.
_SERVICE_PARAMS = {
    "container-logs": ("log_params",),
    "umf-rti": ("umf_params",),
    "netshoot": ("netshoot_params",),
    "axone-logs": ("axone_params",),
    "cms": ("cms_start_datetime", "cms_end_datetime"),
    "core-dumps": ("core_dump_params",),
    "prometheus": ("prometheus_params",),
}


def _jsonable(value):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return value


def _collection_parameters(request: dict) -> dict:
    """Parameters of the selected services only, keyed by service id."""
    params = {}
    for service in request["services"]:
        keys = _SERVICE_PARAMS.get(service, ())
        if len(keys) == 1:
            params[service] = _jsonable(request[keys[0]])
        else:
            params[service] = {key: _jsonable(request[key]) for key in keys}
    return params


def _start_audit(request: dict, user: dict) -> str:
    event = audit_store.record(
        "collection",
        user,
        services=list(request["services"]),
        parameters=_collection_parameters(request),
        status="running",
        finished_at=None,
        error=None,
        package=None,
    )
    return event["id"]


def _fail_audit(event_id: str, error: BaseException) -> None:
    if isinstance(error, HTTPException):
        if error.status_code == 499:
            status = "cancelled"
        elif error.status_code in (409, 422):
            status = "rejected"
        else:
            status = "failed"
        detail = str(error.detail)
    else:
        status, detail = "failed", f"Unexpected error: {type(error).__name__}"
    audit_store.update(
        event_id, status=status, error=detail, finished_at=audit_store.now_iso()
    )


def _finish_audit(event_id: str, filename: str, size_bytes: int, archive) -> None:
    """Mark the collection done and keep its zip. A failed archive is recorded,
    but doesn't take the package away from the user who just collected it."""
    archive_error = None
    try:
        archive(event_id)
    except OSError as e:
        archive_error = f"Could not archive the package: {e}"
    audit_store.update(
        event_id,
        status="success",
        error=archive_error,
        finished_at=audit_store.now_iso(),
        package={"filename": filename, "size_bytes": size_bytes},
    )


def _package_filename() -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return f"iomt_diagnostics_{ts}.zip"


@router.get("/zip")
def download_diagnostics(
    request: dict = Depends(collection_request),
    core: client.CoreV1Api = Depends(get_core_v1_api),
    batch: client.BatchV1Api = Depends(get_batch_v1_api),
    user: dict = Depends(audit_user),
):
    """Collect container logs, a UMF RTI capture, an Axone log CSV export, node
    core dumps, firewall settings
    and/or a time slice of the Prometheus database into one zip, returned in the
    response. The UI uses POST /packages instead, so large packages go straight
    to disk on the browser side too."""
    event_id = _start_audit(request, user)
    try:
        temp_zip = _collect(request, core, batch)
    except BaseException as e:
        _fail_audit(event_id, e)
        raise
    filename = _package_filename()
    size_bytes = temp_zip.seek(0, os.SEEK_END)
    temp_zip.seek(0)
    _finish_audit(
        event_id,
        filename,
        size_bytes,
        lambda eid: audit_store.archive_stream(eid, temp_zip),
    )

    # The zip is built in full first (on disk), then streamed to the client.
    return StreamingResponse(
        _stream_and_close(temp_zip),
        media_type="application/zip",
        # 'attachment' so don't try open in browser
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/packages", response_model=PackageResponse)
def create_package(
    request: dict = Depends(collection_request),
    core: client.CoreV1Api = Depends(get_core_v1_api),
    batch: client.BatchV1Api = Depends(get_batch_v1_api),
    user: dict = Depends(audit_user),
) -> PackageResponse:
    """Same collection as GET /zip, but the package stays on the backend's disk
    and is downloaded from ``url`` (a plain file download the browser saves to
    disk, so package size doesn't matter)."""
    event_id = _start_audit(request, user)
    out = packages.new_package_file()
    try:
        _collect(request, core, batch, out=out)
    except BaseException as e:
        out.close()
        packages.discard(out.name)
        _fail_audit(event_id, e)
        raise
    out.close()
    package = packages.register(out.name, _package_filename())
    _finish_audit(
        event_id,
        package.filename,
        package.size_bytes,
        lambda eid: audit_store.archive_file(eid, package.path),
    )
    return PackageResponse(
        id=package.id,
        filename=package.filename,
        size_bytes=package.size_bytes,
        url=f"{router.prefix}/packages/{package.id}",
    )


@router.get("/packages/{package_id}")
def download_package(package_id: str):
    """The package file itself (supports resumable Range requests)."""
    package = packages.get(package_id)
    if package is None:
        raise HTTPException(
            status_code=404,
            detail="That package is no longer available. Run the collection again.",
        )
    return FileResponse(
        package.path, media_type="application/zip", filename=package.filename
    )


@router.get("/packages/{package_id}/netshoot-summary")
def get_netshoot_summary(package_id: str) -> dict:
    """Read TShark summaries from the Netshoot archives in a diagnostic package."""
    package = packages.get(package_id)
    if package is None:
        raise HTTPException(
            status_code=404,
            detail="That package is no longer available. Run the collection again.",
        )

    captures = []
    try:
        with zipfile.ZipFile(package.path) as diagnostic_archive:
            archive_names = sorted(
                name
                for name in diagnostic_archive.namelist()
                if name.startswith("netshoot/") and name.endswith(".zip")
            )
            for archive_name in archive_names:
                parts = archive_name.split("/")
                if len(parts) != 3:
                    raise ValueError("Invalid Netshoot archive path")
                with diagnostic_archive.open(archive_name) as nested_file:
                    with zipfile.ZipFile(nested_file) as capture_archive:
                        manifest = json.loads(
                            capture_archive.read("manifest.json")
                        )
                if not isinstance(manifest, dict) or not isinstance(
                    manifest.get("captures"), list
                ):
                    raise ValueError("Invalid Netshoot capture manifest")

                for capture in manifest["captures"]:
                    if not isinstance(capture, dict):
                        raise ValueError("Invalid Netshoot capture entry")
                    tshark_summary = capture.get("tshark_summary")
                    if (
                        tshark_summary is None
                        and capture.get("pcap_status") == "captured"
                    ):
                        tshark_summary = {
                            "status": "unavailable",
                            "message": "No TShark summary is available for this capture.",
                        }
                    captures.append(
                        {
                            "node": parts[1],
                            "target": capture.get("target", {}),
                            "pcap_file": capture.get("pcap_file"),
                            "pcap_status": capture.get("pcap_status", "unknown"),
                            "packet_count": capture.get("packet_count", 0),
                            "tshark_summary": tshark_summary,
                        }
                    )
    except (OSError, zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=500,
            detail="Unable to read Netshoot summaries from this package.",
        ) from exc

    return {"captures": captures}


@router.get("/demo.zip")
def download_demo_logs():
    collected_at = datetime.now(timezone.utc).isoformat()
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"demo_diagnostic_logs_{timestamp}.zip"
    files = {
        "session-summary.txt": (
            "SIMULATED DIAGNOSTIC SESSION\n"
            "This archive contains demonstration data only, not results from a live system.\n"
            f"Collection time (UTC): {collected_at}\n"
        ),
        "logs/system.log": (
            f"{collected_at} INFO [DEMO] System services initialized.\n"
            f"{collected_at} INFO [DEMO] Resource checks completed successfully.\n"
        ),
        "logs/application.log": (
            f"{collected_at} INFO [DEMO] Application service is responding.\n"
            f"{collected_at} WARN [DEMO] Example warning for interface demonstration.\n"
        ),
        "network-diagnostics.txt": (
            "SIMULATED DATA: No live network checks or packet captures are included.\n"
        ),
        "configuration-snapshot.txt": (
            "SIMULATED DATA: No live environment configuration is included.\n"
        ),
        "health-metrics.txt": (
            "SIMULATED DATA: No live health metrics are included.\n"
        ),
    }

    archive = io.BytesIO()
    with zipfile.ZipFile(
        archive, mode="w", compression=zipfile.ZIP_DEFLATED
    ) as zip_file:
        for path, content in files.items():
            zip_file.writestr(path, content)

    return Response(
        content=archive.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
