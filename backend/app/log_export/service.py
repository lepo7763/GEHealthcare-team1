import json
import os
import re
from datetime import datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

import urllib3
from fastapi import HTTPException
from kubernetes.client.exceptions import ApiException

from app.core.k8s_client import get_api_client


AXONE_NAMESPACE = "pm"
AXONE_SERVICE = "axone-log-export-tcp"
AXONE_PORT = 9200
IN_CLUSTER_URL = f"http://{AXONE_SERVICE}.{AXONE_NAMESPACE}.svc.cluster.local:{AXONE_PORT}"
# The API server relays requests under this path to the service. It is the
# in-process equivalent of `kubectl port-forward`, using the same kubeconfig and
# the same :6443 connection as every other collector.
PROXY_PATH = f"/api/v1/namespaces/{AXONE_NAMESPACE}/services/{AXONE_SERVICE}:{AXONE_PORT}/proxy"
CONNECT_TIMEOUT_SECONDS = 5
REQUEST_TIMEOUT_SECONDS = 60
LOCAL_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?")
ENDPOINTS = {
    ("device", "json", False): "/getLogsByDevice",
    ("device", "csv", False): "/getSpecificDeviceLogsInCSV",
    ("device", "json", True): "/getLogsByDeviceAndEvent",
    ("device", "csv", True): "/getLogsByDeviceAndEventInCsv",
    ("all", "json", False): "/getLogsByDate",
    ("all", "csv", False): "/getAllDeviceLogsInCSV",
    ("all", "json", True): "/getLogsByDateAndEvent",
    ("all", "csv", True): "/getLogsByDateAndEventInCsv",
}


class ExportError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# Keep requests at the configured service, including when it returns a redirect.
urlopen = build_opener(_NoRedirect()).open


def _parse_timestamp(value: str, label: str) -> datetime:
    if not LOCAL_TIMESTAMP.fullmatch(value):
        raise ExportError(
            400,
            f"{label} must be a local date and time in YYYY-MM-DDTHH:mm:ss.SSS format, without a time zone.",
        )
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise ExportError(400, f"{label} is not a valid date and time.") from exc


def validate_export(
    scope: str,
    format: str,
    start_timestamp: str,
    end_timestamp: str,
    device_uuid: str | None = None,
    event_category: int | None = None,
) -> dict[str, str | int]:
    """Validate the guide's query rules and produce Axone query parameters."""
    if scope not in {"device", "all"} or format not in {"csv", "json"}:
        raise ExportError(400, "Choose a valid device scope and export format.")

    start = _parse_timestamp(start_timestamp, "Start timestamp")
    end = _parse_timestamp(end_timestamp, "End timestamp")
    if end <= start:
        raise ExportError(400, "End time must be after start time.")

    if scope == "device":
        if end - start > timedelta(days=7):
            raise ExportError(400, "One-device exports cannot exceed 7 days.")
    else:
        if end - start > timedelta(hours=1):
            raise ExportError(400, "All-device exports cannot exceed 1 hour.")
        if start.hour != end.hour:
            raise ExportError(400, "All-device exports require start and end times within the same hour.")

    params: dict[str, str | int] = {
        "startTimestamp": start.isoformat(timespec="milliseconds"),
        "endTimestamp": end.isoformat(timespec="milliseconds"),
    }
    if scope == "device":
        try:
            params["deviceuuid"] = str(UUID(device_uuid or ""))
        except ValueError as exc:
            raise ExportError(400, "Enter a valid device UUID for a one-device export.") from exc
    if event_category is not None:
        params["eventCategory"] = event_category
    return params


def _direct_url() -> str | None:
    """Base URL to call directly, or None to go through the Kubernetes API.

    An explicit AXONE_LOG_EXPORT_URL always wins. A backend running as a pod can
    reach the service itself; one running outside the cluster cannot.
    """
    base_url = os.environ.get("AXONE_LOG_EXPORT_URL", "").strip().rstrip("/")
    if not base_url:
        return IN_CLUSTER_URL if os.environ.get("KUBERNETES_SERVICE_HOST") else None
    try:
        parsed = urlsplit(base_url)
        valid = (
            parsed.scheme in {"http", "https"}
            and parsed.hostname
            and parsed.port != 0
            and not parsed.username
            and not parsed.password
            and not parsed.path
            and not parsed.query
            and not parsed.fragment
        )
    except ValueError:
        valid = False
    if not valid:
        raise ExportError(503, "The Axone log export service URL is not configured correctly.")
    return base_url


def _upstream_error_message(body: bytes) -> str:
    try:
        payload = json.loads(body)
    except ValueError:
        return "The log service rejected the export parameters. Check the time range, device UUID, and event code."
    if isinstance(payload, list) and all(isinstance(message, str) for message in payload) and payload:
        return "; ".join(payload)
    return "The log service rejected the export parameters. Check the time range, device UUID, and event code."


def fetch_export(
    scope: str,
    format: str,
    start_timestamp: str,
    end_timestamp: str,
    device_uuid: str | None = None,
    event_category: int | None = None,
) -> bytes:
    params = validate_export(scope, format, start_timestamp, end_timestamp, device_uuid, event_category)
    endpoint = ENDPOINTS[(scope, format, event_category is not None)]
    accept = "text/csv" if format == "csv" else "application/json"
    base_url = _direct_url()
    if base_url is None:
        status, body = _get_via_kubernetes(endpoint, params, accept)
    else:
        status, body = _get_direct(f"{base_url}{endpoint}?{urlencode(params)}", accept)

    if status == 200:
        return body
    if status == 400:
        raise ExportError(400, _upstream_error_message(body))
    raise ExportError(502, "The Axone log service could not complete the export. Try again later.")


def _get_direct(url: str, accept: str) -> tuple[int, bytes]:
    request = Request(url, headers={"Accept": accept})
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return 200, response.read()
    except HTTPError as exc:
        try:
            return exc.code, exc.read()
        except OSError:
            return exc.code, b""
        finally:
            exc.close()
    except TimeoutError as exc:
        raise ExportError(504, "The Axone log export timed out. Try a shorter time range.") from exc
    except URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise ExportError(504, "The Axone log export timed out. Try a shorter time range.") from exc
        raise ExportError(
            503,
            "Could not reach the Axone log service at the configured address. "
            "Check AXONE_LOG_EXPORT_URL if it is set.",
        ) from exc
    except OSError as exc:
        raise ExportError(503, "The connection to the Axone log service was interrupted. Try again.") from exc


def _get_via_kubernetes(
    endpoint: str, params: dict[str, str | int], accept: str
) -> tuple[int, bytes]:
    """GET the Axone endpoint through the API server's service proxy."""
    # Not connect_get_namespaced_service_proxy_with_path(): it has no way to
    # send the service's own query parameters.
    try:
        with get_api_client(retries=False) as api:  # also disables redirects
            request = api.param_serialize(
                method="GET",
                resource_path=f"{PROXY_PATH}{endpoint}",
                query_params=list(params.items()),
                header_params={"Accept": accept},
                auth_settings=["BearerToken"],
            )
            response = api.call_api(
                *request,
                _request_timeout=(CONNECT_TIMEOUT_SECONDS, REQUEST_TIMEOUT_SECONDS),
            )
            status, body = response.status, response.read()
    except HTTPException as exc:  # kubeconfig could not be loaded
        raise ExportError(exc.status_code, exc.detail) from exc
    except urllib3.exceptions.ReadTimeoutError as exc:
        raise ExportError(504, "The Axone log export timed out. Try a shorter time range.") from exc
    except (ApiException, urllib3.exceptions.HTTPError, OSError) as exc:
        raise ExportError(
            503,
            "Could not reach the device's Kubernetes API. Check the network connection and kubeconfig.",
        ) from exc

    if status == 401:
        raise ExportError(503, "The device rejected the kubeconfig credentials.")
    if status == 403:
        raise ExportError(
            503,
            f"The kubeconfig user may not proxy to services in the '{AXONE_NAMESPACE}' namespace "
            "(needs 'get' on 'services/proxy').",
        )
    if status == 404 or status == 503:
        raise ExportError(
            503,
            f"The Axone log service ({AXONE_NAMESPACE}/{AXONE_SERVICE}) is not available on this device.",
        )
    return status, body


DIAGNOSTIC_EXPORT_FORMAT = "csv"


def validate_axone_params(params) -> None:
    """Raise ExportError if ``AxoneLogParams`` can't produce a valid export.

    ** Called before a diagnostic collection starts so bad filters fail fast
    instead of after the other services have already run.
    """
    if not params.axone_start_timestamp or not params.axone_end_timestamp:
        raise ExportError(400, "Axone Logs requires a start and end time.")
    validate_export(
        scope=params.axone_scope,
        format=DIAGNOSTIC_EXPORT_FORMAT,
        start_timestamp=params.axone_start_timestamp,
        end_timestamp=params.axone_end_timestamp,
        device_uuid=params.axone_device_uuid,
        event_category=params.axone_event_category,
    )


def fetch_axone_csv(params) -> bytes:
    """Fetch the Axone CSV export described by ``AxoneLogParams``."""
    validate_axone_params(params)
    return fetch_export(
        scope=params.axone_scope,
        format=DIAGNOSTIC_EXPORT_FORMAT,
        start_timestamp=params.axone_start_timestamp,
        end_timestamp=params.axone_end_timestamp,
        device_uuid=params.axone_device_uuid,
        event_category=params.axone_event_category,
    )
