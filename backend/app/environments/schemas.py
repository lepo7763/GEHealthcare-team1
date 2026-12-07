from typing import Annotated, Optional

from pydantic import BaseModel, Field, StringConstraints


class EnvironmentCheckRequest(BaseModel):
    host: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=253),
    ] = Field(
        ...,
        description="IPv4/IPv6 address or hostname of the platform to probe",
    )
    port: int = Field(
        default=6443,
        ge=1,
        le=65535,
        description="Kubernetes API server port to probe on the platform",
    )


class ReachabilityResult(BaseModel):
    """Outcome of opening a TCP connection to the platform's Kubernetes port."""

    ok: bool
    status: str
    message: str
    latency_ms: Optional[int] = None


class AuthenticationResult(BaseModel):
    """Outcome of validating the local ~/.kube/config against the cluster."""

    ok: bool
    status: str
    message: str
    allowed: Optional[bool] = None
    reason: Optional[str] = None
    context: Optional[str] = None
    server: Optional[str] = None
    user: Optional[str] = None


class EnvironmentCheckResponse(BaseModel):
    ok: bool
    host: str
    port: int
    reachability: ReachabilityResult
    authentication: AuthenticationResult


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


class EnvironmentDiscoverRequest(BaseModel):
    host: Annotated[
        str,
        StringConstraints(strip_whitespace=True, max_length=253),
    ] = Field(
        default="",
        description=(
            "IP address or hostname of the platform. Leave empty to use the "
            "device on this PC's network that answers on the Kubernetes port."
        ),
    )
    port: int = Field(default=6443, ge=1, le=65535)


class DiscoveredDevice(BaseModel):
    ip: str
    name: str
    # gateway | platform | node | workstation | device
    role: str
    online: bool = True
    mac: Optional[str] = None
    open_ports: list[int] = Field(default_factory=list)
    details: Optional[str] = None


class ClusterNode(BaseModel):
    name: str
    ip: Optional[str] = None
    ready: Optional[bool] = None
    kubelet_version: Optional[str] = None
    os_image: Optional[str] = None
    cpu: Optional[str] = None
    memory: Optional[str] = None


class ClusterInfo(BaseModel):
    ok: bool
    message: str
    version: Optional[str] = None
    nodes: list[ClusterNode] = Field(default_factory=list)
    namespaces: list[str] = Field(default_factory=list)


class NetworkInfo(BaseModel):
    subnet: Optional[str] = None
    subnets: list[str] = Field(default_factory=list)
    gateway: Optional[str] = None
    local_ip: Optional[str] = None
    scanned_hosts: int = 0
    message: str = ""


class SuggestedSettings(BaseModel):
    """Values the other tools can use without the engineer retyping them."""

    host: str
    kubernetes_api: str
    subnet: Optional[str] = None
    namespaces: list[str] = Field(default_factory=list)
    node_ips: list[str] = Field(default_factory=list)


class EnvironmentDiscoverResponse(BaseModel):
    ok: bool
    host: str
    port: int
    reachability: ReachabilityResult
    authentication: AuthenticationResult
    cluster: ClusterInfo
    network: NetworkInfo
    devices: list[DiscoveredDevice]
    settings: SuggestedSettings
