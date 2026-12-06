"""
Analyzes a diagnostic package (zip or unzipped folder). Each file is routed to the analyzer
of the tool that produced it (see analyzers/__init__.py), and every tool found gets its own
section in the report. The UI then lets the engineer pick which tools to look at.
"""

import json
import zipfile
from typing import BinaryIO, List, Sequence, Tuple

from .analyzers import TOOLS
from .analyzers.kubernetes import (  # noqa: F401  (re-exported for privacy.py and tests)
    K8S_TIMESTAMP,
    classify_line,
    normalize_error,
    parse_log_path as _parse_log_path,
)
from .schemas import AnalysisReport
from .sources import (  # noqa: F401
    MAX_UNCOMPRESSED_BYTES,
    InvalidLogArchiveError,
    PackageFile,
    files_from_folder,
    files_from_zip,
)

KNOWN_LAYOUT_HINT = (
    "Expected a diagnostic package with files like axone/<name>.csv or "
    "logs/<namespace>/<pod>/<container>.log. UMF RTI captures use umf_rti/; "
    "Wireshark summaries use Netshoot PCAPs under netshoot/. View these in the "
    "corresponding tabs when available."
)


def analyze_package(files: List[PackageFile]) -> AnalysisReport:
    """Runs every tool's analyzer over its files and assembles one report."""
    report = AnalysisReport()
    by_tool = {tool_id: [] for tool_id, _ in TOOLS}
    manifest_seen = False

    for f in files:
        if f.path == "manifest.json":
            _read_manifest(f, report)
            manifest_seen = True
            continue
        owner = next((tool_id for tool_id, module in TOOLS if module.claims(f.path)), None)
        if owner is None:
            report.skipped_files.append(f"{f.path} (no analyzer for this tool yet)")
        else:
            by_tool[owner].append(f)

    for tool_id, module in TOOLS:
        if not by_tool[tool_id]:
            continue
        section = module.analyze(by_tool[tool_id], report.skipped_files)
        if section is not None:
            setattr(report, tool_id, section)
            report.tools_detected.append(tool_id)

    # A package where collection failed for everything still has a useful manifest
    if not report.tools_detected and not (manifest_seen and report.collection_errors):
        raise InvalidLogArchiveError(f"No logs found that we know how to analyze. {KNOWN_LAYOUT_HINT}")
    return report


def analyze_log_archive(file: BinaryIO) -> AnalysisReport:
    """Analyzes a zip produced by the Diagnostics collect step (or GET /api/logs/zip)."""
    return analyze_package(files_from_zip(file))


def analyze_log_folder(uploads: Sequence[tuple]) -> AnalysisReport:
    """Analyzes an unzipped package: (relative_path, binary file, size) for each file."""
    return analyze_package(files_from_folder(uploads))


def _read_manifest(f: PackageFile, report: AnalysisReport) -> None:
    """Copies collection time and fetch failures from the collector's manifest.json."""
    try:
        manifest = json.loads(f.read())
    except (ValueError, zipfile.BadZipFile, RuntimeError, OSError):
        report.skipped_files.append("manifest.json (not valid JSON)")
        return
    report.collected_at = manifest.get("timestamp_utc")
    report.collection_errors = manifest.get("errors") or []


# ---------------------------------------------------------------------------
# Zip helpers still used by the privacy scan (privacy.py), which is zip-only for now
# ---------------------------------------------------------------------------


def open_log_archive(file: BinaryIO) -> Tuple[zipfile.ZipFile, list]:
    """Opens an uploaded zip and returns (zipfile, file entries)."""
    try:
        zf = zipfile.ZipFile(file)
    except zipfile.BadZipFile as e:
        raise InvalidLogArchiveError("File is not a valid zip archive") from e

    entries = [info for info in zf.infolist() if not info.is_dir()]
    if sum(info.file_size for info in entries) > MAX_UNCOMPRESSED_BYTES:
        zf.close()
        raise InvalidLogArchiveError(
            f"Archive unzips to more than {MAX_UNCOMPRESSED_BYTES // (1024 * 1024)} MB"
        )
    return zf, entries


def read_log_text(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> str:
    """Reads one file from the zip as text. Raises zipfile.BadZipFile/RuntimeError if unreadable."""
    return zf.read(info).decode("utf-8", errors="replace")
