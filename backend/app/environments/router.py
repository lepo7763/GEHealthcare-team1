from fastapi import APIRouter

from kubernetes import client, config

from .discovery import (
    apply_cluster_labels,
    collect_cluster_info,
    discover_network,
    resolve_ipv4,
)
from .schemas import (
    AuthenticationResult,
    ClusterInfo,
    ReachabilityResult,
    EnvironmentCheckRequest,
    EnvironmentCheckResponse,
    EnvironmentDiscoverRequest,
    EnvironmentDiscoverResponse,
    SuggestedSettings,
)
from .service import (
    check_authentication,
    check_reachability,
)

router = APIRouter(prefix="/api/environments", tags=["Environments"])


@router.post("/check", response_model=EnvironmentCheckResponse)
def check_environment(req: EnvironmentCheckRequest) -> EnvironmentCheckResponse:
    """
    Runs both readiness gates for the Environments step.

    Reachability probes the operator-supplied host; authentication probes the
    cluster described by ~/.kube/config. See service.py for why these can point
    at different machines.
    """
    reachability = check_reachability(req.host, req.port)
    authentication = check_authentication()

    return EnvironmentCheckResponse(
        ok=reachability.ok and authentication.ok,
        host=req.host,
        port=req.port,
        reachability=reachability,
        authentication=authentication,
    )


@router.post("/discover", response_model=EnvironmentDiscoverResponse)
def discover_environment(req: EnvironmentDiscoverRequest) -> EnvironmentDiscoverResponse:
    """
    Identifies the network and cluster settings from one platform address.

    Devices come from this PC's networks; cluster details are read with the
    credentials in the local ~/.kube/config.
    """
    typed_ip = resolve_ipv4(req.host) if req.host else None
    network, devices = discover_network(typed_ip)

    host = req.host
    if not host:
        # Nothing typed: use whichever device answers on the Kubernetes port.
        candidate = next((d for d in devices if req.port in d.open_ports), None)
        host = candidate.ip if candidate else ""

    if not host:
        message = f"No device on this PC's networks answered on port {req.port}."
        empty = AuthenticationResult(ok=False, status="skipped", message="Skipped: no platform found.")
        return EnvironmentDiscoverResponse(
            ok=False,
            host="",
            port=req.port,
            reachability=ReachabilityResult(ok=False, status="not_found", message=message),
            authentication=empty,
            cluster=ClusterInfo(ok=False, message="Skipped: no platform found."),
            network=network,
            devices=devices,
            settings=SuggestedSettings(host="", kubernetes_api="", subnet=network.subnet),
        )

    reachability = check_reachability(host, req.port)

    configuration = client.Configuration()
    try:
        config.load_kube_config(client_configuration=configuration)
    except Exception:
        pass  # check_authentication reports the precise reason
    authentication = check_authentication()

    cluster = collect_cluster_info(configuration, authentication)
    devices = apply_cluster_labels(devices, host, cluster)

    return EnvironmentDiscoverResponse(
        ok=reachability.ok and authentication.ok,
        host=host,
        port=req.port,
        reachability=reachability,
        authentication=authentication,
        cluster=cluster,
        network=network,
        devices=devices,
        settings=SuggestedSettings(
            host=host,
            kubernetes_api=f"{host}:{req.port}",
            subnet=network.subnet,
            namespaces=cluster.namespaces,
            node_ips=[n.ip for n in cluster.nodes if n.ip],
        ),
    )
