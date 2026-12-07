"""Convert a recording's `discovery.db` into an RTI Admin Console style
"discovery data" XML (participants, each with its publications/subscriptions).

Recording Service stores the builtin discovery topics (DCPSParticipant,
DCPSPublication, DCPSSubscription) as flat SQLite tables with RTI's native
encodings: enum ints, nanosecond durations, raw byte keys, and `\\x1e`/`\\x1f`
delimited lists (records / fields). This module decodes those into the element
layout Admin Console writes.

Not reproducible from discovery.db: the TypeCode `serialized_data` (the DB holds
an XTypes TypeObject, a different encoding) and endpoint sizing fields such as
`max_sample_serialized_size`. `<type_code/>` is emitted empty.
"""

import sqlite3
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

_REC = "\x1e"
_FLD = "\x1f"
_INFINITE_NS = 2147483649147483647  # DURATION_INFINITE as stored by the recorder

_DURABILITY = {0: "VOLATILE", 1: "TRANSIENT_LOCAL", 2: "TRANSIENT", 3: "PERSISTENT"}
_HISTORY = {0: "KEEP_LAST_HISTORY_QOS", 1: "KEEP_ALL_HISTORY_QOS"}
_LIVELINESS = {
    0: "AUTOMATIC_LIVELINESS_QOS",
    1: "MANUAL_BY_PARTICIPANT_LIVELINESS_QOS",
    2: "MANUAL_BY_TOPIC_LIVELINESS_QOS",
}
_RELIABILITY = {0: "BEST_EFFORT_RELIABILITY_QOS", 1: "RELIABLE_RELIABILITY_QOS"}
_ACK = {
    0: "PROTOCOL_ACKNOWLEDGMENT_MODE",
    1: "APPLICATION_AUTO_ACKNOWLEDGMENT_MODE",
    2: "APPLICATION_ORDERED_ACKNOWLEDGMENT_MODE",
    3: "APPLICATION_EXPLICIT_ACKNOWLEDGMENT_MODE",
}
_OWNERSHIP = {0: "SHARED_OWNERSHIP_QOS", 1: "EXCLUSIVE_OWNERSHIP_QOS"}
_DEST_ORDER = {
    0: "BY_RECEPTION_TIMESTAMP_DESTINATIONORDER_QOS",
    1: "BY_SOURCE_TIMESTAMP_DESTINATIONORDER_QOS",
}
_ACCESS_SCOPE = {
    0: "INSTANCE_PRESENTATION_QOS",
    1: "TOPIC_PRESENTATION_QOS",
    2: "GROUP_PRESENTATION_QOS",
}
_TYPE_CONSISTENCY = {
    0: "DISALLOW_TYPE_COERCION",
    1: "ALLOW_TYPE_COERCION",
}
_SERVICE = {
    0: "NO_SERVICE_QOS",
    1: "PERSISTENCE_SERVICE_QOS",
    2: "QUEUING_SERVICE_QOS",
    3: "ROUTING_SERVICE_QOS",
    4: "RECORDING_SERVICE_QOS",
    5: "REPLAY_SERVICE_QOS",
    6: "DATABASE_INTEGRATION_SERVICE_QOS",
}
_SAMPLE_STATE = {1: "READ_SAMPLE_STATE", 2: "NOT_READ_SAMPLE_STATE"}
_VIEW_STATE = {1: "NEW_VIEW_STATE", 2: "NOT_NEW_VIEW_STATE"}
_INSTANCE_STATE = {
    1: "ALIVE_INSTANCE_STATE",
    2: "NOT_ALIVE_DISPOSED_INSTANCE_STATE",
    4: "NOT_ALIVE_NO_WRITERS_INSTANCE_STATE",
}


# --- low-level helpers -------------------------------------------------------


def _el(parent: ET.Element, tag: str, text: Any = None) -> ET.Element:
    e = ET.SubElement(parent, tag)
    if text is not None:
        e.text = str(text)
    return e


def _enum(table: Dict[int, str], v: Any) -> str:
    try:
        return table.get(int(v), str(v))
    except (TypeError, ValueError):
        return str(v)


def _bool(v: Any) -> str:
    return "true" if v else "false"


def _hex_bytes(b: Optional[bytes]) -> str:
    return ", ".join(f"{x:x}" for x in (b or b""))


def _hex_key(b: Optional[bytes]) -> str:
    """16-byte DDS key as four big-endian 32-bit hex words."""
    b = b or b""
    return ", ".join(f"{int.from_bytes(b[i:i + 4], 'big'):x}" for i in range(0, len(b), 4))


def _duration(parent: ET.Element, tag: str, ns: Any, inner: Optional[str] = None) -> None:
    """Write <tag>[<inner>]<sec/><nanosec/></...>; `inner` wraps (e.g. 'period')."""
    outer = _el(parent, tag)
    box = _el(outer, inner) if inner else outer
    if ns is None or int(ns) >= _INFINITE_NS:
        _el(box, "sec", "DURATION_INFINITE_SEC")
        _el(box, "nanosec", "DURATION_INFINITE_NSEC")
    else:
        sec, nsec = divmod(int(ns), 1_000_000_000)
        _el(box, "sec", sec)
        _el(box, "nanosec", nsec)


def _timestamp(parent: ET.Element, tag: str, ns: Any) -> None:
    sec, nsec = divmod(int(ns or 0), 1_000_000_000)
    t = _el(parent, tag)
    _el(t, "sec", sec)
    _el(t, "nanosec", nsec)


def _limit(v: Any) -> str:
    return "LENGTH_UNLIMITED" if v is None or int(v) < 0 else str(v)


def _records(raw: Optional[str]) -> List[List[str]]:
    if not raw:
        return []
    return [r.split(_FLD) for r in raw.split(_REC) if r != ""]


def _kv(fields: List[str]) -> Dict[str, str]:
    out = {}
    for f in fields:
        if "=" in f:
            k, v = f.split("=", 1)
            out[k] = v
    return out


def _locators(parent: ET.Element, tag: str, raw: Optional[str]) -> None:
    outer = _el(parent, tag)
    recs = _records(raw)
    if not recs:
        return
    container = _el(outer, "value")
    for rec in recs:
        kv = _kv(rec)
        e = _el(container, "element")
        _el(e, "kind", kv.get("kind", ""))
        _el(e, "port", kv.get("port", ""))
        addr = kv.get("address", "")
        _el(e, "address", ", ".join(f"{int(x):x}" for x in addr.split(".") if x != ""))


def _properties(parent: ET.Element, raw: Optional[str]) -> None:
    outer = _el(parent, "property")
    recs = _records(raw)
    if not recs:
        _el(outer, "value")
        return
    container = _el(outer, "value")
    for rec in recs:
        e = _el(container, "element")
        _el(e, "name", rec[0] if len(rec) > 0 else "")
        _el(e, "value", rec[1] if len(rec) > 1 else "")
        _el(e, "propagate", _bool(rec[2] == "1") if len(rec) > 2 else "false")


def _user_data(parent: ET.Element, tag: str, blob: Optional[bytes]) -> None:
    outer = _el(parent, tag)
    _el(outer, "value", _hex_bytes(blob) if blob else "")


def _opaque(parent: ET.Element, tag: str, blob: Optional[bytes]) -> None:
    if blob:
        _user_data(parent, tag, blob)
    else:
        _el(parent, tag)


def _version(parent: ET.Element, tag: str, ver: Optional[str]) -> None:
    parts = (ver or "").split(".")
    names = ["major", "minor", "release", "revision"]
    e = _el(parent, tag)
    for n, p in zip(names, parts):
        _el(e, n, p)


def _rtps(parent: ET.Element, row: dict, prefix: str) -> None:
    pv = str(row.get(f"{prefix}_rtps_protocol_version", "")).split(".")
    e = _el(parent, "rtps_protocol_version")
    _el(e, "major", pv[0] if pv and pv[0] else "")
    _el(e, "minor", pv[1] if len(pv) > 1 else "0")
    _el(_el(parent, "rtps_vendor_id"), "value", _hex_bytes(row.get(f"{prefix}_rtps_vendor_id")))


def _partition(parent: ET.Element, raw: Optional[str]) -> None:
    names = [n for n in (raw or "").split(_FLD) if n != ""]
    if not names:
        _el(parent, "partition")
        return
    container = _el(_el(parent, "partition"), "name")
    for n in names:
        _el(container, "element", n)


def _empty_value(parent: ET.Element, tag: str) -> None:
    _el(parent, tag)


# --- row -> element ----------------------------------------------------------


def _sample_info(parent: ET.Element, r: dict) -> None:
    si = _el(parent, "sample_info")
    _el(si, "sample_state", _enum(_SAMPLE_STATE, r["SampleInfo_sample_state"]))
    _el(si, "view_state", _enum(_VIEW_STATE, r["SampleInfo_view_state"]))
    _el(si, "instance_state", _enum(_INSTANCE_STATE, r["SampleInfo_instance_state"]))
    _timestamp(si, "source_timestamp", r["SampleInfo_source_timestamp"])
    _el(_el(si, "instance_handle"), "value", _hex_bytes(r["SampleInfo_instance_handle"]))
    _el(_el(si, "publication_handle"), "value", "HANDLE_NIL")
    for f in ("disposed_generation_count", "no_writers_generation_count",
              "sample_rank", "generation_rank", "absolute_generation_rank"):
        _el(si, f, r[f"SampleInfo_{f}"])
    _el(si, "valid_data", _bool(r["SampleInfo_valid_data"]))
    _timestamp(si, "reception_timestamp", r["SampleInfo_reception_timestamp"])
    for f in ("publication_sequence_number", "reception_sequence_number"):
        v = int(r[f"SampleInfo_{f}"] or 0)
        e = _el(si, f)
        _el(e, "high", v >> 32)
        _el(e, "low", v & 0xFFFFFFFF)
    for base in ("publication_virtual", "original_publication_virtual",
                 "related_original_publication_virtual"):
        _el(_el(si, f"{base}_guid"), "value", _hex_bytes(r[f"SampleInfo_{base}_guid"]))
        v = int(r[f"SampleInfo_{base}_sequence_number"] or 0)
        e = _el(si, f"{base}_sequence_number")
        _el(e, "high", v >> 32)
        _el(e, "low", v & 0xFFFFFFFF)
    _el(si, "flag", r["SampleInfo_flag"])
    for f in ("source_guid", "related_source_guid", "related_subscription_guid"):
        _el(_el(si, f), "value", _hex_bytes(r[f"SampleInfo_{f}"]))


def _participant_data(parent: ET.Element, r: dict) -> None:
    p = "ParticipantData"
    pd = _el(parent, "participant_data")
    _el(pd, "dds_builtin_endpoints", r[f"{p}_dds_builtin_endpoints"])
    _locators(pd, "default_unicast_locators", r[f"{p}_default_unicast_locators"])
    _el(pd, "domain_id", r[f"{p}_domain_id"])
    _el(_el(pd, "key"), "value", _hex_key(r[f"{p}_key"]))
    _duration(pd, "lease_duration", r[f"{p}_lease_duration"])
    _locators(pd, "metatraffic_multicast_locators", r[f"{p}_metatraffic_multicast_locators"])
    _locators(pd, "metatraffic_unicast_locators", r[f"{p}_metatraffic_unicast_locators"])
    _el(_el(pd, "participant_name"), "name", r[f"{p}_participant_name"])
    _version(pd, "product_version", r[f"{p}_product_version"])
    _properties(pd, r[f"{p}_property"])
    _rtps(pd, r, p)
    _el(_el(pd, "service"), "kind", _enum(_SERVICE, r[f"{p}_service"]))
    ti = _el(_el(pd, "transport_info"), "value")
    for rec in _records(r[f"{p}_transport_info"]):
        kv = _kv(rec)
        e = _el(ti, "element")
        _el(e, "class_id", kv.get("class_id", ""))
        _el(e, "message_size_max", kv.get("message_size_max", ""))
    _user_data(pd, "user_data", r[f"{p}_user_data"])


def _common_qos(parent: ET.Element, r: dict, p: str, writer: bool) -> None:
    d = _el(parent, "durability")
    _el(d, "kind", f"{_enum(_DURABILITY, r[f'{p}_durability_kind'])}_DURABILITY_QOS")
    _el(d, "direct_communication", _bool(r[f"{p}_durability_direct_communication"]))
    if writer:
        ds = _el(parent, "durability_service")
        _duration(ds, "service_cleanup_delay", r[f"{p}_durability_service_cleanup_delay"])
        _el(ds, "history_kind", _enum(_HISTORY, r[f"{p}_durability_service_history_kind"]))
        _el(ds, "history_depth", r[f"{p}_durability_service_history_depth"])
        for f in ("max_samples", "max_instances", "max_samples_per_instance"):
            _el(ds, f, _limit(r[f"{p}_durability_service_{f}"]))
    _duration(parent, "deadline", r[f"{p}_deadline_period"], "period")
    _duration(parent, "latency_budget", r[f"{p}_latency_budget_duration"], "duration")
    lv = _el(parent, "liveliness")
    _el(lv, "kind", _enum(_LIVELINESS, r[f"{p}_liveliness_kind"]))
    ld = _el(lv, "lease_duration")
    _duration_into(ld, r[f"{p}_liveliness_lease_duration"])
    _el(lv, "assertions_per_lease_duration", r[f"{p}_liveliness_assertions_per_lease_duration"])
    rl = _el(parent, "reliability")
    _el(rl, "kind", _enum(_RELIABILITY, r[f"{p}_reliability_kind"]))
    mb = _el(rl, "max_blocking_time")
    _duration_into(mb, r[f"{p}_reliability_max_blocking_time"])
    _el(rl, "acknowledgment_kind", _enum(_ACK, r[f"{p}_reliability_acknowledgment_kind"]))


def _duration_into(box: ET.Element, ns: Any) -> None:
    if ns is None or int(ns) >= _INFINITE_NS:
        _el(box, "sec", "DURATION_INFINITE_SEC")
        _el(box, "nanosec", "DURATION_INFINITE_NSEC")
    else:
        sec, nsec = divmod(int(ns), 1_000_000_000)
        _el(box, "sec", sec)
        _el(box, "nanosec", nsec)


def _dest_order_and_presentation(parent: ET.Element, r: dict, p: str) -> None:
    do = _el(parent, "destination_order")
    _el(do, "kind", _enum(_DEST_ORDER, r[f"{p}_destination_order_kind"]))
    tol = _el(do, "source_timestamp_tolerance")
    _duration_into(tol, r[f"{p}_destination_order_source_timestamp_tolerance"])


def _presentation(parent: ET.Element, r: dict, p: str) -> None:
    pr = _el(parent, "presentation")
    _el(pr, "access_scope", _enum(_ACCESS_SCOPE, r[f"{p}_presentation_access_scope"]))
    _el(pr, "coherent_access", _bool(r[f"{p}_presentation_coherent_access"]))
    _el(pr, "ordered_access", _bool(r[f"{p}_presentation_ordered_access"]))
    _el(pr, "drop_incomplete_coherent_set", "true")


def _publication(parent: ET.Element, r: dict) -> None:
    p = "PublicationData"
    el = _el(parent, "element")
    pd = _el(el, "publication_data")
    _el(_el(pd, "key"), "value", _hex_key(r[f"{p}_key"]))
    _el(_el(pd, "participant_key"), "value", _hex_key(r[f"{p}_participant_key"]))
    _el(pd, "topic_name", r[f"{p}_topic_name"])
    _el(pd, "type_name", r[f"{p}_type_name"])
    _common_qos(pd, r, p, writer=True)
    _duration(pd, "lifespan", r[f"{p}_lifespan_duration"], "duration")
    _user_data(pd, "user_data", r[f"{p}_user_data"])
    _el(_el(pd, "owernship"), "kind", _enum(_OWNERSHIP, r[f"{p}_ownership_kind"]))  # sic
    _el(_el(pd, "ownership_strength"), "value", r[f"{p}_ownership_strength"])
    _dest_order_and_presentation(pd, r, p)
    _presentation(pd, r, p)
    _partition(pd, r[f"{p}_partition"])
    _opaque(pd, "topic_data", r[f"{p}_topic_data"])
    _opaque(pd, "group_data", r[f"{p}_group_data"])
    _el(pd, "type_code")  # TypeCode cannot be rebuilt from the stored TypeObject
    _el(_el(pd, "publisher_key"), "value", _hex_key(r[f"{p}_publisher_key"]))
    _properties(pd, r[f"{p}_property"])
    _locators(pd, "unicast_locators", r[f"{p}_unicast_locators"])
    _el(_el(pd, "virtual_guid"), "value", _hex_bytes(r[f"{p}_virtual_guid"]))
    _el(_el(pd, "service"), "kind", _enum(_SERVICE, r[f"{p}_service"]))
    _rtps(pd, r, p)
    _version(pd, "product_version", r[f"{p}_product_version"])
    _el(pd, "disable_positive_acks", _bool(r[f"{p}_disable_positive_acks"]))
    _el(_el(pd, "publication_name"), "name", r[f"{p}_publication_name"])
    _el(_el(pd, "locator_filter"), "locator_filters")
    _el(_el(pd, "data_tags"), "tags")
    _sample_info(el, r)


def _subscription(parent: ET.Element, r: dict) -> None:
    p = "SubscriptionData"
    el = _el(parent, "element")
    sd = _el(el, "subscription_data")
    _el(_el(sd, "key"), "value", _hex_key(r[f"{p}_key"]))
    _el(_el(sd, "participant_key"), "value", _hex_key(r[f"{p}_participant_key"]))
    _el(sd, "topic_name", r[f"{p}_topic_name"])
    _el(sd, "type_name", r[f"{p}_type_name"])
    _common_qos(sd, r, p, writer=False)
    _el(_el(sd, "owernship"), "kind", _enum(_OWNERSHIP, r[f"{p}_ownership_kind"]))  # sic
    _dest_order_and_presentation(sd, r, p)
    _user_data(sd, "user_data", r[f"{p}_user_data"])
    tbf = _el(sd, "time_based_filter")
    _duration_into(_el(tbf, "minimum_separation"), r[f"{p}_time_based_filter_minimum_separation"])
    _presentation(sd, r, p)
    _partition(sd, r[f"{p}_partition"])
    tc = _el(sd, "type_consistency")
    _el(tc, "kind", _enum(_TYPE_CONSISTENCY, r[f"{p}_type_consistency_kind"]))
    # Not stored in discovery.db; these are the QoS defaults.
    for f, v in (("ignore_sequence_bounds", "true"), ("ignore_string_bounds", "true"),
                 ("ignore_member_names", "false"), ("prevent_type_widening", "false"),
                 ("force_type_validation", "false"), ("ignore_enum_literal_names", "false")):
        _el(tc, f, v)
    _opaque(sd, "topic_data", r[f"{p}_topic_data"])
    _opaque(sd, "group_data", r[f"{p}_group_data"])
    _el(sd, "type_code")
    _el(_el(sd, "subscriber_key"), "value", _hex_key(r[f"{p}_subscriber_key"]))
    _properties(sd, r[f"{p}_property"])
    _locators(sd, "unicast_locators", r[f"{p}_unicast_locators"])
    _locators(sd, "multicast_locators", r[f"{p}_multicast_locators"])
    _el(_el(sd, "content_filter_property"), "expression_parameters")
    _el(_el(sd, "virtual_guid"), "value", _hex_bytes(r[f"{p}_virtual_guid"]))
    _el(_el(sd, "service"), "kind", _enum(_SERVICE, r[f"{p}_service"]))
    _rtps(sd, r, p)
    _version(sd, "product_version", r[f"{p}_product_version"])
    _el(sd, "disable_positive_acks", _bool(r[f"{p}_disable_positive_acks"]))
    _el(sd, "expects_inline_qos", "false")
    _el(_el(sd, "subscription_name"), "name", r[f"{p}_subscription_name"])
    _el(_el(sd, "data_tags"), "tags")
    _sample_info(el, r)


# --- public API ---------------------------------------------------------------


def _load(con: sqlite3.Connection, table: str, key_col: str) -> List[dict]:
    """Load rows, keeping only the newest sample per endpoint key."""
    try:
        cur = con.execute(f'SELECT * FROM "{table}" ORDER BY SampleInfo_reception_timestamp')
    except sqlite3.Error:
        return []
    names = [d[0] for d in cur.description]
    latest: Dict[bytes, dict] = {}
    for row in cur:
        r = dict(zip(names, row))
        latest[r.get(key_col) or b""] = r
    return list(latest.values())


def load_discovery(db_path: str) -> Tuple[List[dict], List[dict], List[dict]]:
    """Read (participants, publications, subscriptions) from a discovery.db.

    Each list holds the newest sample per endpoint, as raw column dicts.
    """
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return (
            _load(con, "DCPSParticipant", "ParticipantData_key"),
            _load(con, "DCPSPublication", "PublicationData_key"),
            _load(con, "DCPSSubscription", "SubscriptionData_key"),
        )
    finally:
        con.close()


def build_discovery_xml(db_path: str, domain_id: Optional[int] = None) -> str:
    """Return Admin Console style discovery XML for the given discovery.db path."""
    participants, pubs, subs = load_discovery(db_path)

    version = (participants[0]["ParticipantData_product_version"] if participants else "") or ""
    root = ET.Element("system")
    _version(root, "product_version", version)
    _el(
        root,
        "serialization_date",
        datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] + " UTC",
    )
    procs = _el(_el(root, "processes"), "value")
    dps = _el(_el(_el(procs, "element"), "domain_participants"), "value")

    for part in participants:
        pkey = part["ParticipantData_key"]
        entry = _el(dps, "element")
        _el(entry, "domain_id", part["ParticipantData_domain_id"])
        _participant_data(entry, part)
        _sample_info(entry, part)
        pub_el = _el(_el(entry, "publications"), "value")
        for r in pubs:
            if r["PublicationData_participant_key"] == pkey:
                _publication(pub_el, r)
        sub_el = _el(_el(entry, "subscriptions"), "value")
        for r in subs:
            if r["SubscriptionData_participant_key"] == pkey:
                _subscription(sub_el, r)

    ET.indent(root)
    header = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f"<!-- Discovery data file in RTI Admin Console {version} format, "
        "generated by the IoMT Analysis Tool from the Recording Service discovery.db -->\n"
    )
    return header + ET.tostring(root, encoding="unicode")
