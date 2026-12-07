"""
Environment discovery: from one platform address (or none) work out
the network layout and the cluster's basic settings.

Everything here is best-effort. Devices are found by TCP-probing the platform's
/24 on a few well-known ports, so a device that answers none of them is not
listed, and a role is only a guess from the ports and addresses we saw.
"""

import ipaddress
import re
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional, Tuple

from kubernetes import client
from kubernetes.client.exceptions import ApiException

from .schemas import (
    AuthenticationResult,
    ClusterInfo,
    ClusterNode,
    DiscoveredDevice,
    NetworkInfo,
)

PROBE_PORTS = (6443, 22, 80, 443, 445, 3389)
PROBE_TIMEOUT_SECONDS = 0.4
PROBE_WORKERS = 128
K8S_TIMEOUT_SECONDS = 4


def resolve_ipv4(host: str) -> Optional[str]:
    try:
        return socket.gethostbyname(host)
    except OSError:
        return None


def local_ip_toward(ip: str) -> Optional[str]:
    """The address this machine would use to reach `ip` (no packet is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((ip, 9))
            return s.getsockname()[0]
    except OSError:
        return None


def _probe(ip: str) -> Tuple[str, List[int]]:
    open_ports = []
    for port in PROBE_PORTS:
        try:
            with socket.create_connection((ip, port), timeout=PROBE_TIMEOUT_SECONDS):
                open_ports.append(port)
        except OSError:
            continue
    return ip, open_ports


def sweep_subnet(network: ipaddress.IPv4Network) -> Dict[str, List[int]]:
    """Returns {ip: open_ports} for every address that accepted a connection."""
    hosts = [str(h) for h in network.hosts()]
    with ThreadPoolExecutor(max_workers=PROBE_WORKERS) as pool:
        return {ip: ports for ip, ports in pool.map(_probe, hosts) if ports}


def _run(cmd: List[str]) -> str:
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            errors="replace",  # Windows prints localized, non-UTF-8 text
            timeout=5,
            check=False,
        ).stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def default_gateway() -> Optional[str]:
    """This machine's real default gateway, read from its routing table."""
    out = _run(["route", "print", "-4"])
    best = None  # (metric, gateway)
    for m in re.finditer(
        r"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\d+\.\d+\.\d+\.\d+)\s+\S+\s+(\d+)",
        out,
        re.M,
    ):  # Windows
        cand = (int(m.group(2)), m.group(1))
        best = min(best, cand) if best else cand
    if best:
        return best[1]
    m = re.search(r"default via (\d+\.\d+\.\d+\.\d+)", _run(["ip", "route", "show", "default"]))
    if m:  # Linux
        return m.group(1)
    m = re.search(r"gateway:\s*(\d+\.\d+\.\d+\.\d+)", _run(["route", "-n", "get", "default"]))
    return m.group(1) if m else None  # macOS


def _nudge(ip: str) -> None:
    """A UDP send forces the OS to ARP for `ip` if it is on our LAN."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.1)
            s.sendto(b".", (ip, 9))
    except OSError:
        pass


_ARP_LINE = re.compile(
    r"(\d+\.\d+\.\d+\.\d+)\)?\s+(?:at\s+)?([0-9a-fA-F]{1,2}(?:[:-][0-9a-fA-F]{1,2}){5})"
)


def arp_neighbours(network: ipaddress.IPv4Network) -> Dict[str, str]:
    """{ip: mac} of devices on `network` that answered at layer 2."""
    hosts = [str(h) for h in network.hosts()]
    with ThreadPoolExecutor(max_workers=PROBE_WORKERS) as pool:
        list(pool.map(_nudge, hosts))
    found: Dict[str, str] = {}
    for m in _ARP_LINE.finditer(_run(["arp", "-a"]) or _run(["arp", "-an"])):
        ip, mac = m.group(1), m.group(2).lower().replace("-", ":")
        if mac in ("ff:ff:ff:ff:ff:ff", "00:00:00:00:00:00") or mac.startswith(
            ("01:00:5e", "33:33")
        ):
            continue
        if ipaddress.ip_address(ip) in network and ip in hosts:
            found[ip] = mac
    return found


def _quantity_gib(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    if value.endswith("Ki") and value[:-2].isdigit():
        return f"{int(value[:-2]) / 1024 / 1024:.1f} GiB"
    return value


def _node_ip(node) -> Optional[str]:
    for address in node.status.addresses or []:
        if address.type == "InternalIP":
            return address.address
    return None


def collect_cluster_info(
    configuration: client.Configuration, auth: AuthenticationResult
) -> ClusterInfo:
    if not auth.ok:
        return ClusterInfo(
            ok=False, message="Skipped: cluster authentication did not pass."
        )

    configuration.retries = 0
    api_client = client.ApiClient(configuration=configuration)
    try:
        version = client.VersionApi(api_client).get_code(
            _request_timeout=K8S_TIMEOUT_SECONDS
        )
        core = client.CoreV1Api(api_client)
        nodes = core.list_node(_request_timeout=K8S_TIMEOUT_SECONDS).items
    except ApiException as e:
        hint = " The account may not be allowed to list nodes." if e.status == 403 else ""
        return ClusterInfo(
            ok=False, message=f"Cluster returned HTTP {e.status}.{hint}"
        )
    except Exception as e:
        return ClusterInfo(ok=False, message=f"Could not read cluster details: {e}")

    # Namespaces are optional extra detail; losing them should not fail the rest.
    try:
        namespaces = sorted(
            n.metadata.name
            for n in core.list_namespace(_request_timeout=K8S_TIMEOUT_SECONDS).items
        )
    except Exception:
        namespaces = []

    def ready(node) -> Optional[bool]:
        for cond in node.status.conditions or []:
            if cond.type == "Ready":
                return cond.status == "True"
        return None

    info = [
        ClusterNode(
            name=n.metadata.name,
            ip=_node_ip(n),
            ready=ready(n),
            kubelet_version=n.status.node_info.kubelet_version,
            os_image=n.status.node_info.os_image,
            cpu=(n.status.capacity or {}).get("cpu"),
            memory=_quantity_gib((n.status.capacity or {}).get("memory")),
        )
        for n in nodes
    ]
    return ClusterInfo(
        ok=True,
        message=f"Read {len(info)} node(s) and {len(namespaces)} namespace(s).",
        version=version.git_version,
        nodes=info,
        namespaces=namespaces,
    )


def _usable_private(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.version == 4 and a.is_private and not (a.is_loopback or a.is_link_local or a.is_unspecified)


def local_ipv4_addresses() -> List[str]:
    """Every private IPv4 address this PC has, one per attached network."""
    found = set()
    # Windows `arp -a` starts one block per local interface: "Interface: 1.2.3.4 --- 0x5"
    for m in re.finditer(r"Interface:\s*(\d+\.\d+\.\d+\.\d+)", _run(["arp", "-a"])):
        found.add(m.group(1))
    # Linux
    for m in re.finditer(r"inet (\d+\.\d+\.\d+\.\d+)/", _run(["ip", "-4", "-o", "addr", "show"])):
        found.add(m.group(1))
    # macOS / fallback
    for m in re.finditer(r"inet (\d+\.\d+\.\d+\.\d+) ", _run(["ifconfig"])):
        found.add(m.group(1))
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.add(info[4][0])
    except OSError:
        pass
    return sorted(ip for ip in found if _usable_private(ip))


def connected_peers() -> Dict[str, List[int]]:
    """{ip: [remote ports]} this PC currently holds established TCP connections to."""
    peers: Dict[str, set] = {}
    for m in re.finditer(
        r"(?:ESTABLISHED|ESTAB)?\s*\S*?(\d+\.\d+\.\d+\.\d+)[:.](\d+)\s+(\d+\.\d+\.\d+\.\d+)[:.](\d+)\s+(?:ESTABLISHED|ESTAB)",
        _run(["netstat", "-n"]),
    ):
        remote_ip, remote_port = m.group(3), int(m.group(4))
        if _usable_private(remote_ip):
            peers.setdefault(remote_ip, set()).add(remote_port)
    return {ip: sorted(ports) for ip, ports in peers.items()}


def discover_network(
    platform_ip: Optional[str],
) -> Tuple[NetworkInfo, List[DiscoveredDevice]]:
    """
    Finds what this PC is connected to. The platform address is only a hint:
    every private network the PC is attached to is scanned, and devices that
    the PC already talks to (established TCP connections) are included too.
    """
    local_ips = local_ipv4_addresses()
    if platform_ip and _usable_private(platform_ip):
        seeds = [platform_ip] + local_ips
    else:
        seeds = local_ips
    # One /24 per distinct network, capped so a PC with many adapters (VPNs,
    # virtual switches) cannot trigger a huge sweep. Only private ranges are probed.
    networks: List[ipaddress.IPv4Network] = []
    for ip in seeds:
        net = ipaddress.ip_network(f"{ip}/24", strict=False)
        if net not in networks:
            networks.append(net)
    networks = networks[:4]

    if not networks:
        return NetworkInfo(message="No private network found on this PC to scan."), []

    gateway_ip = default_gateway()
    peers = connected_peers()

    found: Dict[str, List[int]] = {}
    macs: Dict[str, str] = {}
    for net in networks:
        for ip, ports in sweep_subnet(net).items():
            found[ip] = ports
        # ARP applies when this PC has an address inside that network.
        if any(ipaddress.ip_address(lip) in net for lip in local_ips):
            for ip, mac in arp_neighbours(net).items():
                macs[ip] = mac
                found.setdefault(ip, [])

    # Real connections, even to networks we did not sweep, and known cluster pieces.
    for ip, rports in peers.items():
        found.setdefault(ip, [])
    extras = {*local_ips, *([platform_ip] if platform_ip and _usable_private(platform_ip) else [])}
    # A gateway outside every scanned /24 (e.g. 10.140.0.1 for a /16 Wi-Fi) would
    # show up as a one-device network of its own, so it is only listed when it
    # sits inside a network we actually scanned.
    if gateway_ip and any(ipaddress.ip_address(gateway_ip) in n for n in networks):
        extras.add(gateway_ip)
    for ip in extras:
        found.setdefault(ip, [])

    devices: List[DiscoveredDevice] = []
    for ip in sorted(found, key=lambda i: int(ipaddress.ip_address(i))):
        ports = found[ip]
        detail = (
            "Connected to this PC on port " + ", ".join(str(p) for p in peers[ip])
            if ip in peers
            else None
        )
        if ip in local_ips:
            role, name = "workstation", "This workstation"
        elif ip == gateway_ip:
            role, name = "gateway", "Gateway"
        elif 3389 in ports or 445 in ports:
            role, name = "workstation", "Workstation"
        else:
            role, name = "device", "Network device"
        devices.append(
            DiscoveredDevice(
                ip=ip, name=name, role=role, open_ports=ports, mac=macs.get(ip), details=detail
            )
        )

    primary = networks[0]
    return (
        NetworkInfo(
            subnet=str(primary),
            subnets=[str(n) for n in networks],
            gateway=gateway_ip,
            local_ip=local_ips[0] if local_ips else None,
            scanned_hosts=sum(n.num_addresses - 2 for n in networks),
            message=(
                f"Scanned {', '.join(str(n) for n in networks)} using this PC's "
                "network interfaces, ARP table and active connections."
            ),
        ),
        devices,
    )


def apply_cluster_labels(
    devices: List[DiscoveredDevice], host: str, cluster: ClusterInfo
) -> List[DiscoveredDevice]:
    """Marks the platform host and the cluster's nodes once they are known."""
    nodes = {n.ip: n for n in cluster.nodes if n.ip}
    known = {d.ip for d in devices}
    for ip, node in nodes.items():
        if ip not in known:
            devices.append(DiscoveredDevice(ip=ip, name=node.name, role="node"))
    for d in devices:
        if d.role == "workstation" and d.name == "This workstation":
            continue
        if d.ip == host:
            d.role, d.name = "platform", "Platform"
        elif d.ip in nodes:
            d.role, d.name = "node", nodes[d.ip].name
    devices.sort(key=lambda d: int(ipaddress.ip_address(d.ip)))
    return devices
