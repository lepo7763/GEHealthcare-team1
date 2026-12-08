"""Summarize the UMF RTI part of a saved diagnostic package for the Analyze page.

Reads `umf_rti/summary.json` (capture outcome) and `umf_rti/recording/discovery.db`
(who is on the bus, publishing/subscribing to what, with which QoS) from the
package zip. Only metadata is returned; recorded sample values are never read,
since they can contain patient data.
"""

import json
import os
import tempfile
import zipfile
from typing import Callable, Dict, List, Optional

from .discovery_xml import (
    _DURABILITY,
    _RELIABILITY,
    _SERVICE,
    load_discovery,
)

SUMMARY_PATH = "umf_rti/summary.json"
ERROR_PATH = "umf_rti/ERROR.txt"
DISCOVERY_DB_PATH = "umf_rti/recording/discovery.db"
DISCOVERY_XML_PATH = "umf_rti/discovery.xml"


class NoUmfRtiDataError(Exception):
    """The package has no umf_rti/ folder."""


def _short(table: Dict[int, str], value, strip: str = "") -> str:
    try:
        name = table.get(int(value), str(value))
    except (TypeError, ValueError):
        name = str(value)
    return name.replace(strip, "") if strip else name


def _partitions(raw: Optional[str]) -> List[str]:
    return [p for p in (raw or "").split("\x1f") if p]


def _topic_key(table_name: str) -> str:
    """`umfreg@13` -> `umfreg` (recorder tables carry the domain id)."""
    return table_name.split("@", 1)[0]


def _topics(pubs: List[dict], subs: List[dict], samples: Dict[str, int]) -> List[dict]:
    topics: Dict[str, dict] = {}

    def entry(name: str, type_name: str) -> dict:
        return topics.setdefault(
            name,
            {
                "topic": name,
                "type": type_name,
                "writers": 0,
                "readers": 0,
                "reliability": set(),
                "durability": set(),
                "partitions": set(),
                "writer_names": [],
                "reader_names": [],
            },
        )

    for r in pubs:
        t = entry(r["PublicationData_topic_name"], r["PublicationData_type_name"])
        t["writers"] += 1
        t["reliability"].add(
            _short(_RELIABILITY, r["PublicationData_reliability_kind"], "_RELIABILITY_QOS")
        )
        t["durability"].add(_short(_DURABILITY, r["PublicationData_durability_kind"]))
        t["partitions"].update(_partitions(r["PublicationData_partition"]))
        if r["PublicationData_publication_name"]:
            t["writer_names"].append(r["PublicationData_publication_name"])

    for r in subs:
        t = entry(r["SubscriptionData_topic_name"], r["SubscriptionData_type_name"])
        t["readers"] += 1
        t["reliability"].add(
            _short(_RELIABILITY, r["SubscriptionData_reliability_kind"], "_RELIABILITY_QOS")
        )
        t["durability"].add(_short(_DURABILITY, r["SubscriptionData_durability_kind"]))
        t["partitions"].update(_partitions(r["SubscriptionData_partition"]))
        if r["SubscriptionData_subscription_name"]:
            t["reader_names"].append(r["SubscriptionData_subscription_name"])

    out = []
    for name in sorted(topics):
        t = topics[name]
        out.append(
            {
                "topic": name,
                "type": t["type"],
                "writers": t["writers"],
                "readers": t["readers"],
                "reliability": sorted(t["reliability"]),
                "durability": sorted(t["durability"]),
                "partitions": sorted(t["partitions"]),
                "samples": samples.get(name, 0),
            }
        )
    return out


def summarize_package(zip_path: str) -> dict:
    """Return the UMF RTI summary for the package at `zip_path`.

    Raises NoUmfRtiDataError if the package has no umf_rti/ files, and lets
    OSError / zipfile.BadZipFile / ValueError / sqlite3.Error propagate for
    unreadable data (the router turns those into a 500).
    """
    with zipfile.ZipFile(zip_path) as zf:
        return summarize_files(set(zf.namelist()), zf.read)


def summarize_files(names: set, read: Callable[[str], bytes]) -> dict:
    """Same summary from any file source: `names` are package paths, `read` loads one."""
    if not any(n.startswith("umf_rti/") for n in names):
        raise NoUmfRtiDataError

    summary: dict = {}
    if SUMMARY_PATH in names:
        summary = json.loads(read(SUMMARY_PATH))
        if not isinstance(summary, dict):
            raise ValueError("Invalid UMF RTI summary")

    error = None
    if ERROR_PATH in names:
        error = read(ERROR_PATH).decode("utf-8", errors="replace").strip()

    participants: List[dict] = []
    pubs: List[dict] = []
    subs: List[dict] = []
    if DISCOVERY_DB_PATH in names:
        with tempfile.TemporaryDirectory(prefix="umf-rti-analyze-") as tmp:
            db_path = os.path.join(tmp, "discovery.db")
            with open(db_path, "wb") as f:
                f.write(read(DISCOVERY_DB_PATH))
            participants, pubs, subs = load_discovery(db_path)

    samples = {
        _topic_key(k): v for k, v in (summary.get("topic_sample_counts") or {}).items()
    }
    topics = _topics(pubs, subs, samples)

    return {
        "error": error,
        "domain_id": summary.get("domain_id"),
        "duration_seconds": summary.get("duration_seconds"),
        "total_samples": summary.get("total_samples"),
        "warnings": list(summary.get("warnings") or []),
        "recording_files": list(summary.get("recording_files") or []),
        "participants": [
            {
                "name": p["ParticipantData_participant_name"],
                "product_version": p["ParticipantData_product_version"],
                "service": _short(_SERVICE, p["ParticipantData_service"]),
                "domain_id": p["ParticipantData_domain_id"],
            }
            for p in participants
        ],
        "counts": {
            "participants": len(participants),
            "writers": len(pubs),
            "readers": len(subs),
            "topics": len(topics),
            "topics_with_samples": sum(1 for t in topics if t["samples"] > 0),
        },
        "topics": topics,
        "has_discovery": DISCOVERY_DB_PATH in names,
        "has_discovery_xml": DISCOVERY_XML_PATH in names,
    }


def read_discovery_xml(zip_path: str) -> Optional[str]:
    """The package's `umf_rti/discovery.xml` text, or None if it isn't there."""
    with zipfile.ZipFile(zip_path) as zf:
        if DISCOVERY_XML_PATH not in zf.namelist():
            return None
        return zf.read(DISCOVERY_XML_PATH).decode("utf-8")
