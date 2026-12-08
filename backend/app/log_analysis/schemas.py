from pydantic import BaseModel
from typing import Dict, List, Optional


class ContainerSummary(BaseModel):
    namespace: str
    pod: str
    container: str
    # True for <container>_previous.log, i.e. the log from before the container last crashed
    is_previous: bool
    total_lines: int
    error_lines: int
    warning_lines: int
    first_error: Optional[str] = None


class Recommendation(BaseModel):
    # Short name of the likely cause, e.g. "Lost etcd leadership"
    title: str
    # What the field engineer should check or do next
    action: str


class ErrorPattern(BaseModel):
    # Error line with timestamps, numbers and IDs replaced so repeats group together
    pattern: str
    count: int
    # A real line that matched, so the user sees what it actually looked like
    example: str
    # "namespace/pod/container" of every container this error showed up in
    containers: List[str]
    # Suggested next step, when the error matches a known rule (None if we don't recognize it)
    recommendation: Optional[Recommendation] = None


class PrivacyExample(BaseModel):
    container: str
    line_number: int
    # The match with most of the value hidden. Never the raw value: the point of the scan
    # is to find PHI, so the report itself must not leak it.
    masked: str


class PrivacyCategory(BaseModel):
    category: str
    label: str
    count: int
    containers: List[str]
    examples: List[PrivacyExample] = []


class PrivacyReport(BaseModel):
    files_scanned: int
    total_findings: int
    categories: List[PrivacyCategory] = []
    skipped_files: List[str] = []


class KubernetesReport(BaseModel):
    """Container logs collected from the cluster (logs/<namespace>/<pod>/<container>.log)."""

    files_analyzed: int
    total_lines: int
    error_lines: int
    warning_lines: int
    # Containers that restarted at least once (a _previous.log exists for them)
    crashed_containers: List[str] = []
    top_errors: List[ErrorPattern] = []
    # Sorted with the noisiest containers first
    containers: List[ContainerSummary] = []


class AxoneService(BaseModel):
    # friendlyName column, e.g. "SvcAdmDiagUI"
    name: str
    # hostName column: the pod that wrote the line
    host: str
    source_uuid: str
    total: int
    info: int
    warn: int
    error: int
    first_seen: Optional[str] = None
    last_seen: Optional[str] = None
    # Stopped logging well before the end of the export: possibly crashed or hung
    went_quiet: bool = False
    first_error: Optional[str] = None


class AxoneIssue(BaseModel):
    # Description with times, IDs and numbers replaced so repeats group together
    pattern: str
    # Worst level seen for this pattern: ERROR, WARN, or INFO (INFO only for known problems)
    level: str
    count: int
    # A real description that matched, with patient IDs masked
    example: str
    services: List[str]
    first_seen: Optional[str] = None
    last_seen: Optional[str] = None
    # Set when the lines arrive on a steady schedule (e.g. every 300 s): a persistent fault
    interval_seconds: Optional[float] = None
    finding_id: Optional[str] = None
    recommendation: Optional[Recommendation] = None


class AxoneFinding(BaseModel):
    """Several issue patterns that share one known cause, rolled up for the headline view."""

    id: str
    title: str
    action: str
    # "error" or "warning"
    severity: str
    count: int
    services: List[str]
    first_seen: Optional[str] = None
    last_seen: Optional[str] = None
    interval_seconds: Optional[float] = None


class AxoneHealthCheck(BaseModel):
    service: str
    count: int
    last_seen: Optional[str] = None
    last_message: str


class AxoneUserAction(BaseModel):
    action: str
    count: int
    first_seen: Optional[str] = None
    last_seen: Optional[str] = None


class AxoneTimeBucket(BaseModel):
    # Start of the bucket, ISO 8601
    start: str
    info: int = 0
    warn: int = 0
    error: int = 0


class AxoneReport(BaseModel):
    """Summary of the Axone log export CSVs (axone/*.csv)."""

    files_analyzed: int
    total_rows: int
    # Rows we could not parse (wrong column count, bad timestamp)
    skipped_rows: int = 0
    start: Optional[str] = None
    end: Optional[str] = None
    levels: Dict[str, int] = {}
    categories: Dict[str, int] = {}
    findings: List[AxoneFinding] = []
    issues: List[AxoneIssue] = []
    # Sorted with the noisiest services first
    services: List[AxoneService] = []
    health_checks: List[AxoneHealthCheck] = []
    user_actions: List[AxoneUserAction] = []
    bucket_seconds: int = 60
    timeline: List[AxoneTimeBucket] = []
    # How many distinct patients the logs mention. The IDs themselves are never returned.
    patients_mentioned: int = 0


class NetshootCapture(BaseModel):
    node: str
    target: Dict[str, object] = {}
    pcap_file: Optional[str] = None
    pcap_status: str = "unknown"
    packet_count: Optional[int] = None


class NetshootReport(BaseModel):
    captures: List[NetshootCapture] = []


class UmfRtiReport(BaseModel):
    """UMF RTI capture summary; same fields as the saved-package umf-rti-summary."""

    error: Optional[str] = None
    domain_id: Optional[int] = None
    duration_seconds: Optional[int] = None
    total_samples: Optional[int] = None
    warnings: List[str] = []
    recording_files: List[str] = []
    participants: List[dict] = []
    counts: Dict[str, int] = {}
    topics: List[dict] = []
    has_discovery: bool = False
    has_discovery_xml: bool = False
    discovery_xml: Optional[str] = None


class AnalysisReport(BaseModel):
    collected_at: Optional[str] = None
    # Tools found in the package, in display order, e.g. ["axone", "kubernetes", "netshoot"]
    tools_detected: List[str] = []
    kubernetes: Optional[KubernetesReport] = None
    axone: Optional[AxoneReport] = None
    netshoot: Optional[NetshootReport] = None
    umf_rti: Optional[UmfRtiReport] = None
    # Things the collector could not fetch, copied from manifest.json
    collection_errors: List[dict] = []
    # Files in the package we did not analyze, with the reason
    skipped_files: List[str] = []
