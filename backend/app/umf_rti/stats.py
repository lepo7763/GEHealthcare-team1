"""Monitor-style statistics computed from a UMF-RTI recording.

RTI Monitor (.ser) shows live throughput, latency and per-entity counters, which
come from the RTI Monitoring Library. The UMF apps don't publish that data on the
domains we can reach, so we derive the closest equivalents from the samples the
recorder captured:

* throughput  - samples/s and payload bytes/s per topic and per writer
* latency     - reception time minus the writer's source timestamp
* counters    - samples, instances, writers, disposed/unregistered samples, and
                samples lost (gaps in each writer's sequence numbers)

Caveats (repeated in the output so readers of the zip see them):
* Payload size is the size of the recorded JSON, not the bytes on the wire.
* Latency mixes two clocks (writer host vs. capture pod); skew between them shows
  up as an offset, and values can even be negative.
* Sequence gaps only cover the capture window; samples the recorder's history
  dropped would also count as lost.
"""

from __future__ import annotations

import math
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from typing import Iterable, Optional

# DDS instance states as stored by the recorder.
_ALIVE = 1
_DISPOSED = 2
_NO_WRITERS = 4

NOTES = [
    "Derived from the samples recorded during the capture window, not from the RTI Monitoring Library.",
    "payload bytes = size of the recorded JSON sample, not the serialized size on the wire.",
    "latency = reception timestamp (capture pod) - source timestamp (writer host); clock skew between hosts shifts it.",
    "lost_samples = gaps in each writer's publication sequence numbers inside the capture window.",
]

_COLUMNS = (
    '"SampleInfo_reception_timestamp", "SampleInfo_source_timestamp", '
    '"SampleInfo_valid_data", "SampleInfo_instance_state", '
    '"SampleInfo_instance_handle", "SampleInfo_publication_virtual_guid", '
    '"SampleInfo_publication_sequence_number", "rti_json_sample"'
)


def _iso(ns: Optional[int]) -> Optional[str]:
    if ns is None:
        return None
    return datetime.fromtimestamp(ns / 1e9, tz=timezone.utc).isoformat()


def _percentile(sorted_values: list[float], pct: float) -> float:
    """Nearest-rank percentile of an already sorted, non-empty list."""
    rank = max(1, math.ceil(pct / 100 * len(sorted_values)))
    return sorted_values[rank - 1]


def _latency_summary(latencies_ms: list[float]) -> Optional[dict]:
    if not latencies_ms:
        return None
    values = sorted(latencies_ms)
    return {
        "min": round(values[0], 3),
        "avg": round(sum(values) / len(values), 3),
        "p50": round(_percentile(values, 50), 3),
        "p95": round(_percentile(values, 95), 3),
        "max": round(values[-1], 3),
    }


def _lost(sequence_numbers: Iterable[int]) -> int:
    seqs = sorted({s for s in sequence_numbers if s is not None and s > 0})
    if len(seqs) < 2:
        return 0
    return (seqs[-1] - seqs[0] + 1) - len(seqs)


class _Acc:
    """Running totals for one topic or one writer."""

    def __init__(self) -> None:
        self.samples = 0
        self.valid = 0
        self.disposed = 0
        self.unregistered = 0
        self.payload_bytes = 0
        self.latencies_ms: list[float] = []
        self.sequence_numbers: list[int] = []
        self.instances: set[bytes] = set()
        self.writers: set[bytes] = set()
        self.first_ns: Optional[int] = None
        self.last_ns: Optional[int] = None

    def add(self, reception, source, valid, state, instance, writer, seq, payload):
        self.samples += 1
        if valid:
            self.valid += 1
        if state == _DISPOSED:
            self.disposed += 1
        elif state == _NO_WRITERS:
            self.unregistered += 1
        if payload:
            self.payload_bytes += len(payload.encode("utf-8") if isinstance(payload, str) else payload)
        if reception and source:
            self.latencies_ms.append((reception - source) / 1e6)
        if seq is not None:
            self.sequence_numbers.append(seq)
        if instance:
            self.instances.add(bytes(instance))
        if writer:
            self.writers.add(bytes(writer))
        if reception:
            self.first_ns = reception if self.first_ns is None else min(self.first_ns, reception)
            self.last_ns = reception if self.last_ns is None else max(self.last_ns, reception)

    def summary(self, window_s: float) -> dict:
        rate = (lambda n: round(n / window_s, 3)) if window_s > 0 else (lambda n: None)
        return {
            "samples": self.samples,
            "valid_samples": self.valid,
            "disposed_samples": self.disposed,
            "unregistered_samples": self.unregistered,
            "lost_samples": _lost(self.sequence_numbers),
            "payload_bytes": self.payload_bytes,
            "avg_payload_bytes": round(self.payload_bytes / self.samples, 1) if self.samples else 0,
            "samples_per_second": rate(self.samples),
            "payload_bytes_per_second": rate(self.payload_bytes),
            "latency_ms": _latency_summary(self.latencies_ms),
            "first_sample": _iso(self.first_ns),
            "last_sample": _iso(self.last_ns),
        }


def _topic_tables(con: sqlite3.Connection) -> list[str]:
    """User-data tables (one per `topic@domain`) that have the SampleInfo columns."""
    tables = []
    for (name,) in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ):
        cols = {row[1] for row in con.execute(f'PRAGMA table_info("{name}")')}
        if {"SampleInfo_reception_timestamp", "rti_json_sample"} <= cols:
            tables.append(name)
    return sorted(tables)


def compute_monitor_stats(db_path: str, window_seconds: float) -> dict:
    """Throughput, latency and counters per topic and per writer.

    `window_seconds` is how long the recorder ran; rates are averaged over it so
    a quiet topic reads as a low rate rather than an inflated burst.
    """
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    topics_out = []
    writers_out = []
    try:
        for table in _topic_tables(con):
            topic_acc = _Acc()
            per_writer: dict[bytes, _Acc] = defaultdict(_Acc)
            for row in con.execute(f'SELECT {_COLUMNS} FROM "{table}"'):
                reception, source, valid, state, instance, writer, seq, payload = row
                topic_acc.add(*row)
                if writer:
                    per_writer[bytes(writer)].add(*row)

            topic, _, domain = table.partition("@")
            entry = {"topic": topic, "domain": int(domain) if domain.isdigit() else None}
            entry.update(topic_acc.summary(window_seconds))
            entry["instances"] = len(topic_acc.instances)
            entry["writers"] = len(topic_acc.writers)
            topics_out.append(entry)

            for guid, acc in sorted(per_writer.items()):
                w = {"topic": topic, "domain": entry["domain"], "writer_guid": guid.hex()}
                w.update(acc.summary(window_seconds))
                w["instances"] = len(acc.instances)
                writers_out.append(w)
    finally:
        con.close()

    active = [t for t in topics_out if t["samples"]]
    total_samples = sum(t["samples"] for t in topics_out)
    total_bytes = sum(t["payload_bytes"] for t in topics_out)
    return {
        "window_seconds": window_seconds,
        "totals": {
            "topics_recorded": len(topics_out),
            "topics_with_data": len(active),
            "writers": len(writers_out),
            "samples": total_samples,
            "lost_samples": sum(t["lost_samples"] for t in topics_out),
            "payload_bytes": total_bytes,
            "samples_per_second": round(total_samples / window_seconds, 3) if window_seconds > 0 else None,
            "payload_bytes_per_second": round(total_bytes / window_seconds, 3) if window_seconds > 0 else None,
        },
        "topics": topics_out,
        "writers": writers_out,
        "notes": NOTES,
    }
