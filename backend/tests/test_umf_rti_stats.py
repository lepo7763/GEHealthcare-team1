"""Monitor-style stats derived from a UMF-RTI recording (app/umf_rti/stats.py)."""

import io
import json
import os
import shutil
import sqlite3
import tempfile
import zipfile

import pytest

from app.log_collection.schemas import LogCollectionManifest
from app.umf_rti.schemas import UmfRtiCaptureResult
from app.umf_rti.service import write_artifacts
from app.umf_rti.stats import compute_monitor_stats

_COLS = (
    "SampleInfo_reception_timestamp INTEGER, SampleInfo_source_timestamp INTEGER, "
    "SampleInfo_valid_data INTEGER, SampleInfo_instance_state INTEGER, "
    "SampleInfo_instance_handle BLOB, SampleInfo_publication_virtual_guid BLOB, "
    "SampleInfo_publication_sequence_number INTEGER, rti_json_sample STRING"
)
T0 = 1_796_059_957_000_000_000  # ns
WRITER_A = bytes.fromhex("a815ff19bc59" + "00" * 10)
WRITER_B = bytes.fromhex("b0" * 16)
INST = b"\x01" * 16


def _sample(t_ms, latency_ms, seq, writer=WRITER_A, state=1, valid=1, payload='{"x":1}'):
    rx = T0 + t_ms * 1_000_000
    return (rx, rx - latency_ms * 1_000_000, valid, state, INST, writer, seq, payload)


def _make_db(tables):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    con = sqlite3.connect(path)
    for name, rows in tables.items():
        con.execute(f'CREATE TABLE "{name}" ({_COLS})')
        con.executemany(f'INSERT INTO "{name}" VALUES (?,?,?,?,?,?,?,?)', rows)
    con.commit()
    con.close()
    return path


@pytest.fixture
def db():
    paths = []

    def make(tables):
        paths.append(_make_db(tables))
        return paths[-1]

    yield make
    for p in paths:
        os.remove(p)


def test_throughput_and_latency_per_topic(db):
    path = db(
        {
            "umfnum@13": [_sample(0, 10, 1), _sample(1000, 20, 2), _sample(2000, 30, 3), _sample(3000, 40, 4)],
            "umfcfg@13": [],
        }
    )
    stats = compute_monitor_stats(path, window_seconds=4)

    num = next(t for t in stats["topics"] if t["topic"] == "umfnum")
    assert num["domain"] == 13
    assert num["samples"] == 4 and num["valid_samples"] == 4
    assert num["samples_per_second"] == 1.0
    assert num["payload_bytes"] == 4 * len('{"x":1}')
    assert num["payload_bytes_per_second"] == pytest.approx(num["payload_bytes"] / 4)
    assert num["latency_ms"] == {"min": 10.0, "avg": 25.0, "p50": 20.0, "p95": 40.0, "max": 40.0}
    assert num["instances"] == 1 and num["writers"] == 1
    assert num["first_sample"].startswith("2026-11-30T")

    cfg = next(t for t in stats["topics"] if t["topic"] == "umfcfg")
    assert cfg["samples"] == 0 and cfg["latency_ms"] is None

    assert stats["totals"]["topics_recorded"] == 2
    assert stats["totals"]["topics_with_data"] == 1
    assert stats["totals"]["samples"] == 4
    assert stats["notes"]  # caveats travel with the numbers


def test_sequence_gaps_count_as_lost_per_writer(db):
    path = db(
        {
            "umfwav@13": [
                _sample(0, 5, 10),
                _sample(100, 5, 11),
                _sample(200, 5, 14),  # 12 and 13 missing
                _sample(300, 5, 1, writer=WRITER_B),
                _sample(400, 5, 2, writer=WRITER_B),
            ]
        }
    )
    stats = compute_monitor_stats(path, window_seconds=1)

    by_writer = {w["writer_guid"]: w for w in stats["writers"]}
    assert by_writer[WRITER_A.hex()]["lost_samples"] == 2
    assert by_writer[WRITER_B.hex()]["lost_samples"] == 0
    # The topic total adds up per writer, not across writers' sequence spaces.
    wav = stats["topics"][0]
    assert wav["writers"] == 2
    assert stats["totals"]["lost_samples"] == wav["lost_samples"]


def test_disposed_and_unregistered_are_counted(db):
    path = db(
        {
            "umfreg@13": [
                _sample(0, 1, 1),
                _sample(10, 1, 2, state=2, valid=0, payload=None),
                _sample(20, 1, 3, state=4, valid=0, payload=None),
            ]
        }
    )
    reg = compute_monitor_stats(path, window_seconds=10)["topics"][0]
    assert reg["samples"] == 3
    assert reg["valid_samples"] == 1
    assert reg["disposed_samples"] == 1
    assert reg["unregistered_samples"] == 1


def test_tables_without_sampleinfo_are_ignored(db):
    path = db({})
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE internal (x INTEGER)")
    con.commit()
    con.close()
    stats = compute_monitor_stats(path, window_seconds=10)
    assert stats["topics"] == [] and stats["totals"]["samples"] == 0


def test_zero_window_does_not_divide_by_zero(db):
    path = db({"umfnum@13": [_sample(0, 1, 1)]})
    num = compute_monitor_stats(path, window_seconds=0)["topics"][0]
    assert num["samples_per_second"] is None


def test_write_artifacts_adds_monitor_stats(db):
    recording_dir = tempfile.mkdtemp(prefix="umf-rti-stats-")
    shutil.copy(db({"umfnum@13": [_sample(0, 10, 1), _sample(500, 12, 2)]}), os.path.join(recording_dir, "capture.db"))
    result = UmfRtiCaptureResult(
        domain_id=13,
        duration_seconds=10,
        recording_dir=recording_dir,
        recording_files=["capture.db"],
        user_data_file="capture.db",
        topic_sample_counts={"umfnum@13": 2},
        total_samples=2,
    )
    manifest = LogCollectionManifest(timestamp_utc="t", total_logs_collected=0)
    buf = io.BytesIO()
    try:
        with zipfile.ZipFile(buf, "w") as zf:
            write_artifacts(zf, manifest, result)
        with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as zf:
            stats = json.loads(zf.read("umf_rti/monitor_stats.json"))
        assert stats["window_seconds"] == 10
        assert stats["topics"][0]["samples"] == 2
        assert stats["topics"][0]["samples_per_second"] == 0.2
        assert "umf_rti/monitor_stats.json" in manifest.collected_files
    finally:
        shutil.rmtree(recording_dir, ignore_errors=True)
