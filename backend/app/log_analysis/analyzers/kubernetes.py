"""Analyzer for the container logs the collector writes to logs/<namespace>/<pod>/<container>.log."""

import re
import zipfile
from collections import defaultdict
from typing import List, Optional, Tuple

from ..recommendations import recommend_action
from ..schemas import ContainerSummary, ErrorPattern, KubernetesReport
from ..sources import PackageFile

TOP_ERRORS_LIMIT = 10
MAX_PATTERN_LENGTH = 200

# The collector calls K8s with timestamps=True, so every line starts with an RFC 3339 timestamp
# like "2026-10-03T21:13:50.346400123Z ". Strip it so it doesn't hide the log level.
K8S_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\S+\s")

# Services on the box log in different styles, so we check the common ones:
#   plain:  "ERROR something broke"   or "[ERROR]"
#   logfmt: "level=error msg=..."
#   JSON:   {"level":"error", ...}
#   klog (Kubernetes/k3s itself): "E1003 21:10:23.197077 ..." where E = error, W = warning
# Plain words are matched in UPPERCASE only on purpose: lowercase "error" shows up in
# normal messages like "0 errors" or "error rate 0.1%" and would flood the report.
ERROR_RE = re.compile(
    r"\b(ERROR|FATAL|PANIC|CRITICAL|SEVERE)\b"
    r"|^E\d{4}\s"
    r"|Traceback \(most recent call last\)"
    r"|\b\w+(Exception|Error):"
)
# level=/"level": values are lowercase in practice, so these two are case-insensitive
ERROR_LEVEL_RE = re.compile(r"level\"?[=:]\s*\"?(error|fatal|panic|critical)", re.IGNORECASE)
WARNING_RE = re.compile(r"\b(WARN|WARNING)\b|^W\d{4}\s")
WARNING_LEVEL_RE = re.compile(r"level\"?[=:]\s*\"?(warn|warning)\b", re.IGNORECASE)

# Used to turn "Timeout after 1500ms on 10.0.0.5" and "Timeout after 900ms on 10.0.0.7"
# into the same pattern so we can count how often each kind of error happens.
NORMALIZERS = [
    # klog header "E1003 21:10:23.197077   12600 " -> "E " (date, time and PID change every line)
    (re.compile(r"^([IWEF])\d{4} [\d:.]+\s+\d+\s"), r"\1 "),
    (re.compile(r"\d{4}-\d{2}-\d{2}[T ][\d:.]+Z?"), "<TIME>"),
    (re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I), "<UUID>"),
    (re.compile(r"\b\d{1,3}(\.\d{1,3}){3}(:\d+)?\b"), "<IP>"),
    # Go-style durations: 1500ms, 44.12s, 1m46.687s
    (re.compile(r"\b(\d+(\.\d+)?(ns|us|µs|ms|s|m|h))+\b"), "<DURATION>"),
    (re.compile(r"\b[0-9a-f]{8,}\b", re.I), "<HEX>"),
    # Only standalone numbers, so names like "k3s" or "v1" stay readable
    (re.compile(r"\b\d+\b"), "<N>"),
]


def classify_line(line: str) -> Optional[str]:
    """Returns "error", "warning", or None for a single log line."""
    line = K8S_TIMESTAMP.sub("", line, count=1)
    if ERROR_RE.search(line) or ERROR_LEVEL_RE.search(line):
        return "error"
    if WARNING_RE.search(line) or WARNING_LEVEL_RE.search(line):
        return "warning"
    return None


def normalize_error(line: str) -> str:
    """Replaces the parts of an error line that change every time (times, IDs, numbers)."""
    text = K8S_TIMESTAMP.sub("", line, count=1).strip()
    for pattern, placeholder in NORMALIZERS:
        text = pattern.sub(placeholder, text)
    return text[:MAX_PATTERN_LENGTH]


def parse_log_path(path: str) -> Optional[Tuple[str, str, str, bool]]:
    """
    The collector writes logs to logs/<namespace>/<pod>/<container>.log
    (and <container>_previous.log for crashed containers). This is the contract
    with app/log_collection/service.py, so if that path changes this must change too.
    """
    parts = path.split("/")
    if len(parts) != 4 or parts[0] != "logs" or not parts[3].endswith(".log"):
        return None
    namespace, pod, filename = parts[1], parts[2], parts[3][: -len(".log")]
    is_previous = filename.endswith("_previous")
    container = filename[: -len("_previous")] if is_previous else filename
    if not namespace or not pod or not container:
        return None
    return namespace, pod, container, is_previous


def claims(path: str) -> bool:
    """True for every file under logs/, so malformed ones are reported as skipped by us."""
    return path.startswith("logs/")


def analyze(files: List[PackageFile], skipped: List[str]) -> Optional[KubernetesReport]:
    """Summarizes errors and warnings in the container logs. None if there were none."""
    report = KubernetesReport(files_analyzed=0, total_lines=0, error_lines=0, warning_lines=0)
    # pattern -> {"count", "example", "containers"}
    patterns: dict = defaultdict(lambda: {"count": 0, "example": "", "containers": set()})

    for f in files:
        parsed = parse_log_path(f.path)
        if parsed is None:
            skipped.append(f"{f.path} (not a container log)")
            continue
        namespace, pod, container, is_previous = parsed

        try:
            text = f.read_text()
        except (zipfile.BadZipFile, RuntimeError, OSError) as e:
            skipped.append(f"{f.path} (could not read: {e})")
            continue

        label = f"{namespace}/{pod}/{container}"
        summary = ContainerSummary(
            namespace=namespace,
            pod=pod,
            container=container,
            is_previous=is_previous,
            total_lines=0,
            error_lines=0,
            warning_lines=0,
        )

        for line in text.splitlines():
            if not line.strip():
                continue
            summary.total_lines += 1
            level = classify_line(line)
            if level == "error":
                summary.error_lines += 1
                message = K8S_TIMESTAMP.sub("", line, count=1).strip()
                if summary.first_error is None:
                    summary.first_error = message
                entry = patterns[normalize_error(line)]
                entry["count"] += 1
                entry["example"] = entry["example"] or message
                entry["containers"].add(label)
            elif level == "warning":
                summary.warning_lines += 1

        if is_previous:
            report.crashed_containers.append(label)

        report.files_analyzed += 1
        report.total_lines += summary.total_lines
        report.error_lines += summary.error_lines
        report.warning_lines += summary.warning_lines
        report.containers.append(summary)

    if report.files_analyzed == 0:
        return None

    # Noisiest containers first so the field engineer sees the likely culprit at the top
    report.containers.sort(key=lambda c: (-c.error_lines, -c.warning_lines, c.namespace, c.pod))
    report.crashed_containers.sort()
    report.top_errors = [
        ErrorPattern(
            pattern=pattern,
            count=data["count"],
            example=data["example"],
            containers=sorted(data["containers"]),
            recommendation=recommend_action(data["example"]),
        )
        for pattern, data in sorted(patterns.items(), key=lambda kv: -kv[1]["count"])[
            :TOP_ERRORS_LIMIT
        ]
    ]
    return report
