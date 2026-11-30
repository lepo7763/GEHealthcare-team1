"""
Axone section of POST /api/analysis/zip and /api/analysis/folder, plus the shared
zip/folder handling. Uses tests/fixtures/axone_logs_sample.csv, a slice of a real export
from the lab cluster (patient ID replaced with a fake one).
"""

import csv
import io
import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.log_analysis.analyzers.axone import (
    normalize_description,
    parse_timestamp,
    redact_patients,
    steady_interval,
)
from app.log_analysis.sources import strip_wrapper_folders

test_client = TestClient(app)

SAMPLE = (Path(__file__).parent / "fixtures" / "axone_logs_sample.csv").read_bytes()
SAMPLE_PATIENT = "00000000-0000-4000-8000-0000000000aa"
HEADER = [
    "timeStampAndOffset", "processCounter", "concentrationCounter", "logLevel", "hostName",
    "sourceUUID", "friendlyName", "processInfo", "sourceInfo", "eventCategory", "description",
]


def make_zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for path, content in files.items():
            zf.writestr(path, content)
    return buf.getvalue()


def make_csv(rows: list) -> str:
    """rows: (time, level, service, category, description)"""
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)
    writer.writerow(HEADER)
    for when, level, service, category, description in rows:
        writer.writerow(
            [when, "1", "1", level, f"{service.lower()}-pod", "uuid-" + service, service,
             "p[1:1]", "Src.java:1", category, description]
        )
    return out.getvalue()


def upload_zip(data: bytes):
    return test_client.post(
        "/api/analysis/zip", files={"file": ("package.zip", data, "application/zip")}
    )


def upload_folder(files: dict):
    return test_client.post(
        "/api/analysis/folder",
        files=[("files", (path.rsplit("/", 1)[-1], content)) for path, content in files.items()],
        data={"paths": list(files.keys())},
    )


@pytest.fixture(scope="module")
def sample_report():
    response = upload_zip(make_zip({"axone/axone_all_logs.csv": SAMPLE}))
    assert response.status_code == 200
    return response.json()


# ---------------------------------------------------------------------------
# 1. The real sample export
# ---------------------------------------------------------------------------


def test_sample_is_detected_as_axone_only(sample_report):
    assert sample_report["tools_detected"] == ["axone"]
    assert sample_report["kubernetes"] is None
    axone = sample_report["axone"]
    assert axone["files_analyzed"] == 1
    assert axone["total_rows"] == 150
    assert axone["levels"] == {"INFO": 90, "WARN": 48, "ERROR": 12}
    assert axone["start"] == "2026-11-15T01:00:00.193Z"
    assert axone["end"] == "2026-11-15T01:58:56.637Z"


def test_ping_timeouts_are_the_top_finding_and_recur_every_five_minutes(sample_report):
    top = sample_report["axone"]["findings"][0]

    assert top["id"] == "diag_ping_timeout"
    assert top["severity"] == "error"
    assert top["count"] == 12
    assert top["interval_seconds"] == 300


def test_dns_failures_roll_up_into_one_finding_across_services(sample_report):
    """Both halves of the DDS getHostByName pair are one problem: router-2 doesn't resolve."""
    finding = next(f for f in sample_report["axone"]["findings"] if f["id"] == "dds_name_resolution")

    assert finding["title"] == "DDS can't resolve axone-router-2"
    assert finding["count"] == 48
    assert len(finding["services"]) == 8
    issues = [i for i in sample_report["axone"]["issues"] if i["finding_id"] == "dds_name_resolution"]
    assert len(issues) == 2
    # The pattern that doesn't name the host still points at it
    assert all("axone-router-2" in i["recommendation"]["action"] for i in issues)


def test_known_problems_logged_at_info_are_still_findings(sample_report):
    ids = {f["id"] for f in sample_report["axone"]["findings"]}

    assert {"site_config_invalid", "registry_unavailable"} <= ids


def test_services_are_ranked_noisiest_first(sample_report):
    services = sample_report["axone"]["services"]

    assert services[0]["name"] == "SvcAdmDiagUI"
    assert services[0]["error"] == 12
    assert services[0]["first_error"].startswith("Request/Response Timeout")


def test_user_actions_are_grouped_without_their_timestamps(sample_report):
    actions = {a["action"]: a["count"] for a in sample_report["axone"]["user_actions"]}

    assert actions["DiagnosticsUI-Viewed performance details"] == 5
    assert actions["Viewing Home Screen"] == 3
    assert not any("time ::" in a for a in actions)


def test_health_checks_ignore_config_dumps_mentioning_health_check(sample_report):
    checks = {h["service"]: h for h in sample_report["axone"]["health_checks"]}

    assert checks["axone-router1-hc"]["count"] == 6
    assert checks["SvcAdmCfgUI"]["last_message"] == "Health check successful..."
    # "isHealthCheckMessage=false" inside Platform Sync's SiteConfigDTO is not a health check
    assert "SvcAxPlatSync" not in checks


def test_timeline_covers_the_whole_export_in_minute_buckets(sample_report):
    axone = sample_report["axone"]

    assert axone["bucket_seconds"] == 60
    assert len(axone["timeline"]) == 59
    assert sum(b["error"] for b in axone["timeline"]) == 12
    assert sum(b["info"] + b["warn"] + b["error"] for b in axone["timeline"]) == 150


# ---------------------------------------------------------------------------
# 2. Patient IDs never leave the backend
# ---------------------------------------------------------------------------


def test_sample_patient_id_is_counted_but_never_returned(sample_report):
    assert sample_report["axone"]["patients_mentioned"] == 1
    assert SAMPLE_PATIENT not in json.dumps(sample_report)


def test_patient_ids_in_errors_are_masked_everywhere():
    csv_text = make_csv(
        [
            ("2026-11-15T01:00:00.000+0000", "ERROR", "SvcSmoothTrend", "General",
             "Failed to publish stream for patient 1a2b3c4d-0000-4000-8000-00000000feed"),
            ("2026-11-15T01:01:00.000+0000", "ERROR", "SvcSmoothTrend", "General",
             "Meta rejected: patient id 9f9f9f9f-0000-4000-8000-00000000cafe version 1"),
            ("2026-11-15T01:02:00.000+0000", "WARN", "SvcHL7", "General", "patientId=MRN00482913 dropped"),
        ]
    )

    body = upload_zip(make_zip({"axone/a.csv": csv_text})).text

    for raw in ("1a2b3c4d-0000-4000-8000-00000000feed", "9f9f9f9f-0000-4000-8000-00000000cafe", "MRN00482913"):
        assert raw not in body
    assert "for patient <redacted>" in body
    assert json.loads(body)["axone"]["patients_mentioned"] == 3


@pytest.mark.parametrize(
    "text, expected",
    [
        ("data for patient f5125ff4-7a83-4d30-8034-14a98d509815", "data for patient <redacted>"),
        ("patient id f5125ff4-7a83, version 1", "patient id <redacted>, version 1"),
        ('{"patientId": "A12345"}', '{"patientId": "<redacted>"}'),
        # Ordinary words after "patient" are left alone
        ("patient data synced", "patient data synced"),
    ],
)
def test_redact_patients(text, expected):
    assert redact_patients(text) == expected


# ---------------------------------------------------------------------------
# 3. Grouping and timing helpers
# ---------------------------------------------------------------------------


def test_normalize_keeps_numbered_host_names_apart():
    a = normalize_description("getaddrinfo error for host axone-router-1 after 12 tries")
    b = normalize_description("getaddrinfo error for host axone-router-2 after 30 tries")

    assert a != b
    assert a == "getaddrinfo error for host axone-router-1 after <N> tries"


def test_steady_interval_needs_a_regular_schedule():
    assert steady_interval([0, 300, 600, 901, 1200]) == 300
    assert steady_interval([0, 10, 400, 410, 2000]) is None
    assert steady_interval([0, 300]) is None


@pytest.mark.parametrize(
    "value",
    ["2026-11-15T01:00:00.193+0000", "2026-11-14T20:00:00.193-05:00", "2026-11-15T01:00:00.193Z"],
)
def test_timestamps_from_export_and_api_guide_parse_to_the_same_instant(value):
    assert parse_timestamp(value) == pytest.approx(1794704400.193)


def test_service_that_stops_logging_is_flagged_as_quiet():
    rows = [("2026-11-15T01:%02d:00.000+0000" % m, "INFO", "SvcBusy", "General", "tick") for m in range(60)]
    rows.append(("2026-11-15T01:05:00.000+0000", "INFO", "SvcStopped", "General", "last words"))

    services = {s["name"]: s for s in upload_zip(make_zip({"axone/a.csv": make_csv(rows)})).json()["axone"]["services"]}

    assert services["SvcStopped"]["went_quiet"] is True
    assert services["SvcBusy"]["went_quiet"] is False


def test_unparseable_rows_are_counted_not_fatal():
    csv_text = make_csv(
        [
            ("2026-11-15T01:00:00.000+0000", "WARN", "SvcA", "General", "ok"),
            ("not a time", "WARN", "SvcA", "General", "bad row"),
        ]
    )

    axone = upload_zip(make_zip({"axone/a.csv": csv_text})).json()["axone"]

    assert axone["total_rows"] == 1
    assert axone["skipped_rows"] == 1


# ---------------------------------------------------------------------------
# 4. Package handling: several tools, wrapper folders, unzipped folder upload
# ---------------------------------------------------------------------------


def test_package_with_several_tools_reports_each_one():
    data = make_zip(
        {
            "manifest.json": json.dumps({"timestamp_utc": "2026-11-15T02:00:00+00:00", "errors": []}),
            "axone/axone_all_logs.csv": SAMPLE,
            "logs/axone/router/router.log": "ERROR lookup axone-router-2: no such host\n",
            "firewall/zones.txt": "public",
        }
    )

    body = upload_zip(data).json()

    assert body["tools_detected"] == ["axone", "kubernetes"]
    assert body["axone"]["total_rows"] == 150
    assert body["kubernetes"]["error_lines"] == 1
    assert body["collected_at"] == "2026-11-15T02:00:00+00:00"
    assert body["skipped_files"] == ["firewall/zones.txt (no analyzer for this tool yet)"]


def test_zip_of_the_package_folder_is_unwrapped():
    """Right-click > compress on the extracted folder adds one folder level on top."""
    body = upload_zip(make_zip({"diagnostics-2026-11-15/axone/axone_all_logs.csv": SAMPLE})).json()

    assert body["tools_detected"] == ["axone"]


def test_unzipped_folder_upload_matches_zip_upload(sample_report):
    response = upload_folder(
        {
            "diagnostics-2026-11-15/axone/axone_all_logs.csv": SAMPLE,
            "diagnostics-2026-11-15/manifest.json": json.dumps({"timestamp_utc": "t", "errors": []}),
        }
    )

    assert response.status_code == 200
    body = response.json()
    assert body["collected_at"] == "t"
    assert body["axone"] == sample_report["axone"]


def test_folder_upload_with_windows_paths_and_os_clutter():
    body = upload_folder(
        {
            "pkg\\axone\\axone_all_logs.csv": SAMPLE,
            "pkg\\desktop.ini": b"[.ShellClassInfo]",
        }
    ).json()

    assert body["tools_detected"] == ["axone"]
    assert body["skipped_files"] == []


def test_folder_upload_needs_a_path_per_file():
    response = test_client.post(
        "/api/analysis/folder",
        files=[("files", ("a.csv", SAMPLE)), ("files", ("b.csv", SAMPLE))],
        data={"paths": ["axone/a.csv"]},
    )

    assert response.status_code == 400


def test_csv_without_axone_columns_is_skipped():
    response = upload_zip(make_zip({"axone/notes.csv": "name,value\na,1\n"}))

    assert response.status_code == 400
    assert "No logs found" in response.json()["detail"]


def test_package_where_every_collection_failed_still_shows_the_errors():
    failure = {"namespace": "(axone)", "pod": "log-export", "container": "csv", "reason": "Axone log export failed: 500"}
    data = make_zip({"manifest.json": json.dumps({"timestamp_utc": "t", "errors": [failure]})})

    body = upload_zip(data).json()

    assert body["tools_detected"] == []
    assert body["collection_errors"] == [failure]


@pytest.mark.parametrize(
    "paths, depth",
    [
        (["axone/a.csv", "manifest.json"], 0),
        (["pkg/axone/a.csv", "pkg/manifest.json"], 1),
        (["outer/pkg/logs/ns/p/c.log"], 2),
        # Folders that differ at the top are left alone
        (["a/axone/x.csv", "b/axone/y.csv"], 0),
    ],
)
def test_strip_wrapper_folders(paths, depth):
    assert strip_wrapper_folders(paths) == depth
