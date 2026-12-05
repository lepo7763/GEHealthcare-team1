import csv
import io
import json

from fastapi import APIRouter
from fastapi.responses import Response

from app.resource_usage.sampler import get_sampler

router = APIRouter(prefix="/api/resource-usage", tags=["Resource Usage"])

_CSV_FIELDS = [
    "component",
    "namespace",
    "pod",
    "running",
    "first_seen",
    "last_seen",
    "observed_seconds",
    "samples",
    "cpu_cores_avg",
    "cpu_cores_peak",
    "memory_bytes_avg",
    "memory_bytes_peak",
    "rx_bytes",
    "tx_bytes",
]


@router.get("")
def resource_usage():
    """Current usage, rolling history and per-pod aggregates. Starts the sampler on first call."""
    sampler = get_sampler()
    sampler.start()
    return sampler.report()


@router.post("/reset")
def reset_resource_usage():
    sampler = get_sampler()
    sampler.reset()
    sampler.start()
    return {"status": "reset"}


@router.get("/report.json")
def resource_usage_report_json():
    body = json.dumps(get_sampler().report(), indent=2)
    return Response(
        body,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="resource_usage.json"'},
    )


@router.get("/report.csv")
def resource_usage_report_csv():
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=_CSV_FIELDS, extrasaction="ignore")
    writer.writeheader()
    for pod in get_sampler().report()["pods"]:
        writer.writerow(pod)
    return Response(
        buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="resource_usage_pods.csv"'},
    )
