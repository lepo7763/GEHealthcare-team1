import sqlite3
import xml.etree.ElementTree as ET

from app.umf_rti.discovery_xml import build_discovery_xml

PKEY = b"\xa8\x15\xff\x19\xbcYKI\xa7\x87\xe5T\x00\x00\x01\xc1"
INF = 2147483649147483647


def _insert(con, table, values):
    cols = ",".join(f'"{c}"' for c in values)
    con.execute(f'CREATE TABLE IF NOT EXISTS "{table}" ({cols})')
    con.execute(
        f'INSERT INTO "{table}" ({cols}) VALUES ({",".join("?" * len(values))})',
        list(values.values()),
    )


def _sample_info(i=1):
    z = b"\x00" * 16
    d = {
        "reception_timestamp": 1796596109851375998, "source_timestamp": 1796421235717351999,
        "valid_data": 1, "instance_state": 1, "instance_handle": PKEY, "sample_state": 2,
        "view_state": 1, "disposed_generation_count": 0, "no_writers_generation_count": 0,
        "sample_rank": 0, "generation_rank": 0, "absolute_generation_rank": 0,
        "publication_sequence_number": 0, "reception_sequence_number": i,
        "publication_virtual_guid": z, "publication_virtual_sequence_number": 0,
        "original_publication_virtual_guid": z, "original_publication_virtual_sequence_number": 0,
        "related_original_publication_virtual_guid": z,
        "related_original_publication_virtual_sequence_number": 0, "flag": 0,
        "source_guid": z, "related_source_guid": z, "related_subscription_guid": z,
    }
    return {f"SampleInfo_{k}": v for k, v in d.items()}


def _qos(prefix, writer):
    d = {
        "topic_name": "umfreg", "type_name": "umfreg::S", "key": PKEY[:-4] + b"\x80\x00\x00\x02",
        "participant_key": PKEY, "durability_kind": 1, "durability_direct_communication": 1,
        "deadline_period": INF, "latency_budget_duration": 0, "liveliness_kind": 0,
        "liveliness_lease_duration": INF, "liveliness_assertions_per_lease_duration": 3,
        "reliability_kind": 1, "reliability_max_blocking_time": 1500000000,
        "reliability_acknowledgment_kind": 0, "user_data": None, "ownership_kind": 0,
        "destination_order_kind": 1, "destination_order_scope": 0,
        "destination_order_source_timestamp_tolerance": 100000000,
        "presentation_access_scope": 0, "presentation_coherent_access": 0,
        "presentation_ordered_access": 0, "partition": "Access\x1f", "topic_data": None,
        "group_data": None, "property": "", "unicast_locators": "",
        "virtual_guid": PKEY, "service": 3, "rtps_protocol_version": 2.3,
        "rtps_vendor_id": b"\x01\x01", "product_version": "6.1.2.31",
        "disable_positive_acks": 0,
    }
    if writer:
        d.update({
            "durability_service_cleanup_delay": 0, "durability_service_history_kind": 0,
            "durability_service_history_depth": 1, "durability_service_max_samples": -1,
            "durability_service_max_instances": -1,
            "durability_service_max_samples_per_instance": -1,
            "lifespan_duration": 30000000000, "ownership_strength": 0,
            "publisher_key": PKEY, "locator_filter": "", "publication_name": "pubname",
        })
    else:
        d.update({
            "time_based_filter_minimum_separation": 0, "type_consistency_kind": 1,
            "subscriber_key": PKEY, "multicast_locators": "", "subscription_name": "subname",
        })
    return {f"{prefix}_{k}": v for k, v in d.items()}


def _make_db(path):
    con = sqlite3.connect(path)
    part = {
        "key": PKEY, "user_data": None,
        "property": "axone_service_friendlyname\x1faxone-router1\x1f1\x1e",
        "rtps_protocol_version": 2.3, "rtps_vendor_id": b"\x01\x01",
        "dds_builtin_endpoints": 268373055,
        "metatraffic_unicast_locators": "kind=16777217\x1fport=10660\x1fencapsulations=\x1faddress=0.0.0.0.0.0.0.0.0.0.0.0.192.168.0.3\x1e",
        "metatraffic_multicast_locators": "",
        "default_unicast_locators": "kind=16777217\x1fport=10661\x1fencapsulations=\x1faddress=7.250.0.0.0.0.0.0.0.0.0.0.192.168.0.3\x1e",
        "lease_duration": 100000000000, "product_version": "6.1.2.31",
        "participant_name": "RTI Routing Service: AxoneRouter#participant_viewpod",
        "domain_id": 13, "transport_info": "class_id=16777217\x1fmessage_size_max=1400\x1e",
        "service": 3,
    }
    row = {f"ParticipantData_{k}": v for k, v in part.items()}
    row.update(_sample_info(1))
    _insert(con, "DCPSParticipant", row)
    _insert(con, "DCPSParticipant", {**row, **_sample_info(2)})  # duplicate sample
    _insert(con, "DCPSPublication", {**_qos("PublicationData", True), **_sample_info()})
    _insert(con, "DCPSSubscription", {**_qos("SubscriptionData", False), **_sample_info()})
    con.commit()
    con.close()


def _build(tmp_path):
    db = str(tmp_path / "discovery.db")
    _make_db(db)
    text = build_discovery_xml(db, 13)
    return text, ET.fromstring(text.split("\n", 2)[2])


def test_participant_with_endpoints_and_dedup(tmp_path):
    text, root = _build(tmp_path)
    assert text.startswith('<?xml')
    assert "Admin Console 6.1.2.31" in text.split("\n")[1]
    assert root.findtext("product_version/major") == "6"
    assert root.findtext("product_version/revision") == "31"
    parts = root.findall("processes/value/element/domain_participants/value/element")
    assert len(parts) == 1  # duplicate participant sample collapsed
    p = parts[0]
    assert p.findtext("domain_id") == "13"
    assert p.findtext("participant_data/key/value") == "a815ff19, bc59 4b49, a787e554, 1c1".replace(" 4b49, a787e554", "4b49, a787e554")
    assert p.findtext("participant_data/participant_name/name").endswith("participant_viewpod")
    assert p.findtext("participant_data/service/kind") == "ROUTING_SERVICE_QOS"
    assert p.findtext("participant_data/default_unicast_locators/value/element/address").startswith("7, fa,")
    assert p.findtext("participant_data/property/value/element/name") == "axone_service_friendlyname"


def test_publication_and_subscription_qos_decoding(tmp_path):
    _, root = _build(tmp_path)
    pub = root.find(".//publication_data")
    assert pub.findtext("topic_name") == "umfreg"
    assert pub.findtext("durability/kind") == "TRANSIENT_LOCAL_DURABILITY_QOS"
    assert pub.findtext("reliability/kind") == "RELIABLE_RELIABILITY_QOS"
    assert pub.findtext("reliability/max_blocking_time/sec") == "1"
    assert pub.findtext("reliability/max_blocking_time/nanosec") == "500000000"
    assert pub.findtext("deadline/period/sec") == "DURATION_INFINITE_SEC"
    assert pub.findtext("lifespan/duration/sec") == "30"
    assert pub.findtext("durability_service/max_samples") == "LENGTH_UNLIMITED"
    assert pub.findtext("destination_order/kind") == "BY_SOURCE_TIMESTAMP_DESTINATIONORDER_QOS"
    assert pub.findtext("partition/name/element") == "Access"
    sub = root.find(".//subscription_data")
    assert sub.findtext("type_consistency/kind") == "ALLOW_TYPE_COERCION"
    assert sub.findtext("subscription_name/name") == "subname"


def test_empty_db_still_valid(tmp_path):
    db = str(tmp_path / "discovery.db")
    sqlite3.connect(db).close()
    text = build_discovery_xml(db, 13)
    ET.fromstring(text.split("\n", 2)[2])
