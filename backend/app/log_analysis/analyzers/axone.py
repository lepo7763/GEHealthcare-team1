"""
Analyzer for the Axone log export CSVs the diagnostics package writes to axone/*.csv
(see diagnostics/service.py and backend/docs/log-export-api-guide.md for the columns).

Builds a summary a field engineer can act on: which known problems are present, which
services are noisy or went quiet, recurring errors, health checks, and what users did.
Patient IDs are masked in every string we return; only a count of distinct patients is kept.
"""

import csv
import io
import re
import statistics
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional

from ..recommendations import recommend_action
from ..schemas import (
    AxoneFinding,
    AxoneHealthCheck,
    AxoneIssue,
    AxoneReport,
    AxoneService,
    AxoneTimeBucket,
    AxoneUserAction,
    Recommendation,
)
from ..sources import PackageFile
from .kubernetes import NORMALIZERS

REQUIRED_COLUMNS = {"timeStampAndOffset", "logLevel", "description"}
TOP_ISSUES_LIMIT = 15
MAX_PATTERN_LENGTH = 200
MAX_EXAMPLE_LENGTH = 400
# Aim for at most this many bars in the activity chart, whatever the export's time span
MAX_TIMELINE_BUCKETS = 240
BUCKET_SIZES = [60, 300, 900, 1800, 3600, 3 * 3600, 6 * 3600, 24 * 3600]

ERROR_LEVELS = {"ERROR", "FATAL", "SEVERE", "CRITICAL"}
WARN_LEVELS = {"WARN", "WARNING"}
LEVEL_RANK = {"ERROR": 0, "WARN": 1, "INFO": 2}

# "for patient f5125ff4-...", "patient id f5125ff4-...", "patientId=abc123".
# The value must contain a digit, so ordinary words after "patient" ("patient data") are left alone.
PATIENT_RE = re.compile(
    r"\b(patient(?:[ _-]?(?:id|uuid))?[\"']?\s*[:=]?\s*[\"']?)((?=[\w-]*\d)[\w-]+)", re.I
)

# Same idea as the Kubernetes normalizers, but numbers glued to a name stay put, so
# "axone-router-1" and "axone-router-2" remain different hosts instead of both becoming <N>.
AXONE_NORMALIZERS = [rule for rule in NORMALIZERS[1:-1]] + [
    (re.compile(r"(?<![\w.-])\d+(\.\d+)?\b"), "<N>"),
]

# \b so config dumps containing "isHealthCheckMessage=false" don't count as health checks
HEALTH_CHECK_RE = re.compile(r"\bhealth ?check", re.I)
USER_ACTION_RE = re.compile(r'Action:\s*"?(.+?)"?\]?\s*$')
ACTION_TIME_RE = re.compile(r"\s*\(time :: [^)]*\)")


@dataclass
class Rule:
    """A known Axone problem: lines matching `pattern` roll up into one finding."""

    id: str
    pattern: re.Pattern
    title: str
    action: str
    severity: str
    # Also flag INFO lines that match. Some real problems (an invalid site config) are
    # logged at INFO, so level alone would hide them.
    include_info: bool = False
    # Pulls a detail out of each matching line (e.g. the host name) to fill {targets}
    extract: Optional[re.Pattern] = None

    def render(self, targets: List[str]) -> Recommendation:
        names = ", ".join(targets) if targets else "a peer host"
        first = targets[0] if targets else "<host>"
        return Recommendation(
            title=self.title.format(targets=names, first=first),
            action=self.action.format(targets=names, first=first),
        )


# Checked in order, first match wins, so specific signatures come before generic ones.
RULES = [
    Rule(
        id="dds_name_resolution",
        pattern=re.compile(
            r"getaddrinfo error.*name resolution|RTIOsapiSocket_getHostByName", re.I
        ),
        extract=re.compile(r"for host (\S+)"),
        title="DDS can't resolve {targets}",
        action=(
            "Axone services find each other over DDS (RTI Connext), and their peer list "
            "includes {targets}, which cluster DNS can't resolve. Check whether that pod and "
            "its Service exist and are Ready (kubectl get pods,svc -A | grep {first}). If it "
            "should be running, find out why it isn't. If this system is only meant to run "
            "without it, the peer list still points at it: the warnings are noise, but the "
            "DDS configuration should be corrected."
        ),
        severity="warning",
    ),
    Rule(
        id="diag_ping_timeout",
        pattern=re.compile(r"Request/Response Timeout observed during the ping", re.I),
        title="Diagnostics UI pings are timing out",
        action=(
            "The Diagnostics UI pings other Axone services on a schedule and gets no reply. "
            "A steady interval means it fails on every run, not a one-off. Look for a service "
            "below that went quiet or has DDS/DNS errors; the ping target is likely one of them."
        ),
        severity="error",
    ),
    Rule(
        id="site_config_invalid",
        pattern=re.compile(r"Site Config is not Valid|System ID is not available", re.I),
        title="Site configuration is incomplete",
        action=(
            "Platform Sync reports the site config is invalid: systemID is empty and the NTP "
            "servers are blank. Set the System ID and NTP servers in the Config UI; until then "
            "Platform Sync keeps flagging the site config on every sync."
        ),
        severity="warning",
        include_info=True,
    ),
    Rule(
        id="registry_unavailable",
        pattern=re.compile(r"Registry Data Not available", re.I),
        title="Platform Sync can't get registry data",
        action=(
            "Platform Sync keeps retrying because no registry data has arrived. Check that the "
            "registry service is running and reachable from the platform-sync pod."
        ),
        severity="warning",
        include_info=True,
    ),
    Rule(
        id="config_nak",
        # alreadyExists is the normal answer to "create profile" on every restart
        pattern=re.compile(r"status\(Ea52_nak(?!_alreadyExists)\w*\)"),
        title="Config service rejected a request",
        action=(
            "The config service answered with a NAK. Its errorInfo text says why; if it isn't a "
            "known configuration mistake, send the example to engineering."
        ),
        severity="warning",
        include_info=True,
    ),
    Rule(
        id="dds_other",
        pattern=re.compile(r"^!DDS\b"),
        title="Other DDS middleware warnings",
        action=(
            "Warnings from the RTI DDS layer that carries messages between Axone services. "
            "They are usually a symptom of a network or discovery problem; check the other "
            "findings first."
        ),
        severity="warning",
    ),
]


def redact_patients(text: str, seen: Optional[set] = None) -> str:
    """Masks patient IDs. Adds each ID to `seen` (if given) so we can report a count."""

    def replace(match: re.Match) -> str:
        if seen is not None:
            seen.add(match.group(2).lower())
        return f"{match.group(1)}<redacted>"

    return PATIENT_RE.sub(replace, text)


def normalize_description(text: str) -> str:
    for pattern, placeholder in AXONE_NORMALIZERS:
        text = pattern.sub(placeholder, text)
    return text.strip()[:MAX_PATTERN_LENGTH]


def parse_timestamp(value: str) -> Optional[float]:
    """'2026-11-15T01:00:00.193+0000' (the export) or '...-05:00' (API guide) -> epoch seconds."""
    value = (value or "").strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            return datetime.strptime(value, fmt).timestamp()
        except ValueError:
            pass
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def iso(epoch: Optional[float]) -> Optional[str]:
    if epoch is None:
        return None
    text = datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat(timespec="milliseconds")
    return text.replace("+00:00", "Z")


def severity_of(level: str) -> str:
    level = level.upper()
    if level in ERROR_LEVELS:
        return "ERROR"
    if level in WARN_LEVELS:
        return "WARN"
    return "INFO"


def steady_interval(times: List[float]) -> Optional[float]:
    """
    Returns the repeat interval in seconds if `times` arrive on a steady schedule
    (at least 3 lines, 80% of gaps within 10% of the median gap), else None.
    """
    if len(times) < 3:
        return None
    ordered = sorted(times)
    gaps = [b - a for a, b in zip(ordered, ordered[1:])]
    median = statistics.median(gaps)
    if median < 1:
        return None
    tolerance = max(2.0, median * 0.1)
    steady = sum(1 for g in gaps if abs(g - median) <= tolerance)
    return round(median) if steady / len(gaps) >= 0.8 else None


def match_rule(description: str) -> Optional[Rule]:
    for rule in RULES:
        if rule.pattern.search(description):
            return rule
    return None


@dataclass
class _Pattern:
    level: str = "INFO"
    count: int = 0
    example: str = ""
    services: set = field(default_factory=set)
    times: List[float] = field(default_factory=list)
    rule: Optional[Rule] = None
    targets: set = field(default_factory=set)


@dataclass
class _Service:
    name: str
    host: str
    source_uuid: str
    counts: Dict[str, int] = field(default_factory=lambda: {"INFO": 0, "WARN": 0, "ERROR": 0})
    first: Optional[float] = None
    last: Optional[float] = None
    first_error: Optional[str] = None


@dataclass
class _Grouped:
    count: int = 0
    first: Optional[float] = None
    last: Optional[float] = None
    message: str = ""

    def add(self, when: float, message: str = "") -> None:
        self.count += 1
        self.first = when if self.first is None else min(self.first, when)
        if self.last is None or when >= self.last:
            self.last = when
            self.message = message or self.message


def claims(path: str) -> bool:
    return path.startswith("axone/")


def analyze(files: List[PackageFile], skipped: List[str]) -> Optional[AxoneReport]:
    """Summarizes every Axone CSV in the package. None if there were none."""
    # Descriptions can be long config dumps; the default 128 KB field limit is too small
    csv.field_size_limit(16 * 1024 * 1024)

    report = AxoneReport(files_analyzed=0, total_rows=0)
    levels: Dict[str, int] = defaultdict(int)
    categories: Dict[str, int] = defaultdict(int)
    patterns: Dict[str, _Pattern] = defaultdict(_Pattern)
    services: Dict[tuple, _Service] = {}
    health: Dict[str, _Grouped] = defaultdict(_Grouped)
    actions: Dict[str, _Grouped] = defaultdict(_Grouped)
    patients: set = set()
    rows_by_time: List[tuple] = []  # (epoch, severity) for the timeline

    for f in files:
        if not f.path.lower().endswith(".csv"):
            skipped.append(f"{f.path} (not an Axone CSV export)")
            continue
        try:
            text = f.read_text().lstrip("﻿")
        except (zipfile.BadZipFile, RuntimeError, OSError) as e:
            skipped.append(f"{f.path} (could not read: {e})")
            continue

        reader = csv.DictReader(io.StringIO(text))
        if not REQUIRED_COLUMNS.issubset(reader.fieldnames or []):
            skipped.append(f"{f.path} (missing Axone columns; is this a log export CSV?)")
            continue
        report.files_analyzed += 1

        for row in reader:
            description = row.get("description")
            when = parse_timestamp(row.get("timeStampAndOffset"))
            if description is None or when is None:
                report.skipped_rows += 1
                continue

            report.total_rows += 1
            raw_level = (row.get("logLevel") or "UNKNOWN").strip().upper()
            level = severity_of(raw_level)
            levels[raw_level] += 1
            category = (row.get("eventCategory") or "").strip() or "Unknown"
            categories[category] += 1
            rows_by_time.append((when, level))

            host = (row.get("hostName") or "").strip()
            name = (row.get("friendlyName") or "").strip() or host or "(unknown)"
            safe = redact_patients(description, patients)

            svc = services.get((name, host))
            if svc is None:
                svc = services[(name, host)] = _Service(
                    name=name, host=host, source_uuid=(row.get("sourceUUID") or "").strip()
                )
            svc.counts[level] += 1
            svc.first = when if svc.first is None else min(svc.first, when)
            svc.last = when if svc.last is None else max(svc.last, when)
            if level == "ERROR" and svc.first_error is None:
                svc.first_error = safe[:MAX_EXAMPLE_LENGTH]

            if HEALTH_CHECK_RE.search(description):
                health[name].add(when, safe[:MAX_PATTERN_LENGTH])

            if category.lower() == "useraction":
                match = USER_ACTION_RE.search(safe)
                action = ACTION_TIME_RE.sub("", match.group(1) if match else safe).strip()
                actions[action[:MAX_PATTERN_LENGTH]].add(when)

            rule = match_rule(description)
            if level == "INFO" and not (rule and rule.include_info):
                continue
            entry = patterns[normalize_description(safe)]
            entry.count += 1
            entry.example = entry.example or safe[:MAX_EXAMPLE_LENGTH]
            entry.services.add(name)
            entry.times.append(when)
            if LEVEL_RANK[level] < LEVEL_RANK[entry.level]:
                entry.level = level
            if rule:
                entry.rule = rule
                if rule.extract:
                    target = rule.extract.search(description)
                    if target:
                        entry.targets.add(target.group(1))

    if report.files_analyzed == 0:
        return None

    report.levels = dict(sorted(levels.items(), key=lambda kv: -kv[1]))
    report.categories = dict(sorted(categories.items(), key=lambda kv: -kv[1]))
    report.patients_mentioned = len(patients)
    if rows_by_time:
        start = min(t for t, _ in rows_by_time)
        end = max(t for t, _ in rows_by_time)
        report.start, report.end = iso(start), iso(end)
        report.bucket_seconds, report.timeline = _timeline(rows_by_time, start, end)
    else:
        start = end = None

    report.findings, report.issues = _findings_and_issues(patterns)
    report.services = _services(services, start, end)
    report.health_checks = sorted(
        (
            AxoneHealthCheck(
                service=name, count=g.count, last_seen=iso(g.last), last_message=g.message
            )
            for name, g in health.items()
        ),
        key=lambda h: h.service,
    )
    report.user_actions = sorted(
        (
            AxoneUserAction(
                action=action, count=g.count, first_seen=iso(g.first), last_seen=iso(g.last)
            )
            for action, g in actions.items()
        ),
        key=lambda a: (-a.count, a.action),
    )
    return report


def _findings_and_issues(patterns: Dict[str, _Pattern]):
    # Hosts named by any line of a rule, so a pattern without the host in it (the second
    # half of the DDS pair) still says which host is failing
    rule_targets: Dict[str, set] = defaultdict(set)
    for p in patterns.values():
        if p.rule:
            rule_targets[p.rule.id] |= p.targets

    issues: List[AxoneIssue] = []
    by_rule: Dict[str, List[tuple]] = defaultdict(list)
    for pattern, p in patterns.items():
        recommendation = (
            p.rule.render(sorted(rule_targets[p.rule.id]))
            if p.rule
            else recommend_action(p.example)
        )
        issue = AxoneIssue(
            pattern=pattern,
            level=p.level,
            count=p.count,
            example=p.example,
            services=sorted(p.services),
            first_seen=iso(min(p.times)),
            last_seen=iso(max(p.times)),
            interval_seconds=steady_interval(p.times),
            finding_id=p.rule.id if p.rule else None,
            recommendation=recommendation,
        )
        issues.append(issue)
        if p.rule:
            by_rule[p.rule.id].append((p, issue))

    findings: List[AxoneFinding] = []
    for rule in RULES:
        members = by_rule.get(rule.id)
        if not members:
            continue
        rendered = rule.render(sorted(rule_targets[rule.id]))
        times = [t for p, _ in members for t in p.times]
        findings.append(
            AxoneFinding(
                id=rule.id,
                title=rendered.title,
                action=rendered.action,
                severity="error" if any(i.level == "ERROR" for _, i in members) else rule.severity,
                count=sum(i.count for _, i in members),
                services=sorted({s for _, i in members for s in i.services}),
                first_seen=iso(min(times)),
                last_seen=iso(max(times)),
                interval_seconds=members[0][1].interval_seconds if len(members) == 1 else None,
            )
        )
    # Errors first, then whatever touches the most services: a problem shared by nine
    # services is more likely the root cause than one service's local complaint.
    findings.sort(key=lambda f: (f.severity != "error", -len(f.services), -f.count))
    issues.sort(key=lambda i: (LEVEL_RANK[i.level], -i.count, i.pattern))
    return findings, issues[:TOP_ISSUES_LIMIT]


def _services(services: Dict[tuple, _Service], start, end) -> List[AxoneService]:
    span = (end - start) if start is not None else 0
    # A service is "quiet" if its last line is well before the end of the export.
    # Generous threshold so services that only log every few minutes aren't flagged.
    quiet_after = max(900.0, span * 0.25)
    result = [
        AxoneService(
            name=s.name,
            host=s.host,
            source_uuid=s.source_uuid,
            total=sum(s.counts.values()),
            info=s.counts["INFO"],
            warn=s.counts["WARN"],
            error=s.counts["ERROR"],
            first_seen=iso(s.first),
            last_seen=iso(s.last),
            went_quiet=end is not None and s.last is not None and end - s.last > quiet_after,
            first_error=s.first_error,
        )
        for s in services.values()
    ]
    result.sort(key=lambda s: (-s.error, -s.warn, s.name))
    return result


def _timeline(rows: List[tuple], start: float, end: float):
    span = end - start
    size = next((b for b in BUCKET_SIZES if span / b <= MAX_TIMELINE_BUCKETS), BUCKET_SIZES[-1])
    first = int(start // size) * size
    count = int((end - first) // size) + 1
    buckets = [AxoneTimeBucket(start=iso(first + i * size)) for i in range(count)]
    attr = {"INFO": "info", "WARN": "warn", "ERROR": "error"}
    for when, level in rows:
        bucket = buckets[int((when - first) // size)]
        setattr(bucket, attr[level], getattr(bucket, attr[level]) + 1)
    return size, buckets

