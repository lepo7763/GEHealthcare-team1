# IoMT Analysis Tool — GE HealthCare Capstone (Team 1)

**Repository:** https://github.com/lepo7763/GEHealthcare-team1

The IoMT Analysis Tool is a web and desktop application that helps a field engineer collect
diagnostic data from a GE HealthCare **Portrait Mobile** system, without needing
to know Kubernetes or the platform internals. The engineer signs in, discovers the
connected Portrait Mobile environment, picks the diagnostics they want (container logs,
UMF RTI DDS capture, Netshoot packet capture, Axone logs, CMS snapshot, core dumps,
firewall rules, Prometheus metrics), monitors live progress and cluster resource usage,
and downloads one standardized `.zip` package for the engineering team. The tool can also
analyze a package for errors and scan it for patient/personal data (PHI/PII) before it is
shared.

---

## Table of contents

1. [Repository layout](#repository-layout)
2. [Set-up steps](#set-up-steps)
3. [Overview of how the code works](#overview-of-how-the-code-works)
4. [What works & what doesn't](#what-works--what-doesnt)
5. [What we would work on next](#what-we-would-work-on-next)

---

## Repository layout

```
GEHealthcare-team1/
├── backend/                  FastAPI service (Python)
│   ├── app/
│   │   ├── main.py           Creates the app, attaches routers, runs startup/shutdown hooks
│   │   ├── core/             Shared Kubernetes client, Job runner, temp work dirs
│   │   ├── diagnostics/      Orchestrates selected services into one zip package
│   │   ├── log_collection/   /api/logs/* endpoints, container logs, live progress
│   │   ├── umf_rti/          UMF RTI (DDS) capture Job, analysis, and discovery XML
│   │   ├── network_diagnostics/  Netshoot pod discovery + tcpdump captures
│   │   ├── log_export/       Axone log export proxy
│   │   ├── cms/              CMS snapshot collector + restart cleanup reconciliation
│   │   ├── core_dumps/       Core/crash dump discovery and collection
│   │   ├── firewall/         Node firewall snapshot + report
│   │   ├── prometheus/       Prometheus metrics export
│   │   ├── resource_usage/   Live CPU, memory, and network usage sampler (kubelet stats)
│   │   ├── log_analysis/     Error summaries (K8s, Axone, Netshoot, UMF RTI), recommendations, PHI/PII scan
│   │   ├── environments/     Cluster reachability/auth check + LAN/cluster discovery
│   │   └── health/           /api/health
│   ├── tests/                pytest suite (mocks the Kubernetes API)
│   ├── docs/                 Axone log export API guide
│   ├── Dockerfile            Backend image
│   ├── Dockerfile.cms-worker       CMS snapshot worker image
│   └── Dockerfile.netshoot-worker  Netshoot-based capture worker image
├── frontend/                 React 19 + Vite UI
│   ├── src/
│   │   ├── App.jsx           Sign-in, idle lock, routing to Dashboard
│   │   ├── Dashboard.jsx     Side navigation + page switcher (defaults to Environments)
│   │   ├── pages/            Environments, Diagnostics, Log Analysis, Privacy Scan, Resource Usage, Settings
│   │   │   ├── diagnostics/  4-step wizard: Connect → Configure → Review → Collect
│   │   │   ├── logAnalysis/  Zip upload and analysis report views
│   │   │   └── resourceUsage/ Live resource charts and formatting helpers
│   │   └── lib/              Settings, time helpers, password verifier
│   └── tests/                node --test unit tests
├── desktop/                  Electron shell + installers (README inside)
│   ├── src/                  Main process, backend supervision
│   ├── scripts/              One-command dev loop, PyInstaller build
│   └── electron-builder.yml  AppImage (Linux) and NSIS (Windows) packaging
├── kubernetes/               Namespaces, quotas, RBAC, backend Deployment
├── Start.ps1                 Windows helper script to launch backend and frontend together
├── LOCAL_CLUSTER_TESTING.md  Step-by-step live testing guide (Windows)
└── IoMT Analysis Tool Requirements.pdf   Project requirements from GE HealthCare
```

---

## Set-up steps

### Prerequisites

| Tool | Version | Needed for |
|---|---|---|
| Python | 3.13+ (3.14 preferred, so the team matches) | Backend |
| Node.js + npm | Node 20.19+ / 22+ (required by Vite 8) | Frontend |
| Git | any | Cloning |
| `kubectl` | any recent | Live collection against the lab cluster |
| Network access to the MiniEdge (lab Ethernet) | — | Live collection only |

You do **not** need a cluster to run the app or the tests. Without one, use the
demo package download and the analysis pages.

The optional Electron desktop app uses the same Node and Python versions. On Linux,
running the packaged AppImage also needs FUSE 2 (`fuse2` on Arch, `libfuse2` on
Debian/Ubuntu), or launch it with `--appimage-extract-and-run`.

### 1. Clone the repository

```bash
git clone [https://github.com/lepo7763/GEHealthcare-team1.git](https://github.com/lepo7763/GEHealthcare-team1.git)
cd GEHealthcare-team1
```

### 2. Backend

From inside `backend/`:

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Check it is running: open http://127.0.0.1:8000/api/health (should return
`status: ok`). Interactive API docs are at http://127.0.0.1:8000/docs.

### 3. Frontend

In a second terminal, from inside `frontend/`:

```bash
npm ci
npm run dev
```

Open the URL Vite prints (normally http://localhost:5173). Vite forwards every
`/api` request to the backend on port 8000, so both must be running.

> **Windows shortcut:** Once `backend/.venv` and `frontend/node_modules` are set up,
> you can launch both servers in separate PowerShell windows with `.\Start.ps1` from
> the repository root.

### 4. Connect to the lab cluster (live collection only)

1. Plug into the lab network by Ethernet and SSH into the MiniEdge.
2. Copy the k3s kubeconfig (`/etc/rancher/k3s/k3s.yaml`) to your machine and
   change its `server:` address from `127.0.0.1` to the MiniEdge's Ethernet IP.
3. Point `kubectl` at it (`export KUBECONFIG=...` or `$env:KUBECONFIG = ...`)
   and verify with `kubectl get nodes`.
4. For Axone logs from a laptop, port-forward the Axone service and tell the
   backend where it is:
   ```bash
   kubectl -n pm port-forward service/axone-log-export-tcp 9200:9200
   export AXONE_LOG_EXPORT_URL=[http://127.0.0.1:9200](http://127.0.0.1:9200)   # set before starting uvicorn
   ```
5. Apply the cluster RBAC manifests once as needed (read the notes in each file first),
   such as `kubectl apply -f kubernetes/core-dump-rbac.yaml` for container core dumps
   and `kubectl apply -f kubernetes/resource-usage-rbac.yaml` for resource usage monitoring.

> ⚠️ **Never commit the kubeconfig.** It contains a private key for the
> cluster. `.kube/` and `*.kubeconfig` are already in `.gitignore`.

The full Windows walkthrough, including verification commands and
troubleshooting, is in [LOCAL_CLUSTER_TESTING.md](LOCAL_CLUSTER_TESTING.md).
Cluster namespaces and quotas are described in
[kubernetes/README.md](kubernetes/README.md).

### 5. Run the tests

```bash
# backend/
pytest              # backend suite, no cluster needed (Kubernetes API is mocked)

# frontend/
npm test            # unit tests (node --test)
npm run lint
npm run build       # production bundle in frontend/dist/
```

### Optional: run the desktop app

The Electron app runs the same backend and UI in one window. After the steps above:

```bash
cd frontend && npm ci
cd ../desktop && npm ci --ignore-scripts
npm run dev
```

`npm run dev` starts the backend on a free port, starts Vite with its `/api` proxy
pointed at that port, and opens Electron on the Vite URL. Ctrl+C stops all three.
The browser flow in steps 2 and 3 is unchanged. See
[desktop/README.md](desktop/README.md) for installer builds, packaging, and CI.

---

## Overview of how the code works

### Big picture

```
 Browser / Electron (React UI)
     │  /api/*
     ▼
 FastAPI backend ──────────────► Kubernetes API (k3s on the MiniEdge)
     │                              │
     │                              ├─ reads pod/container logs & kubelet stats
     │                              ├─ launches short-lived Jobs (UMF RTI, CMS,
     │                              │   core dumps, firewall, Netshoot capture)
     │                              └─ execs into containers (/var/corefiles)
     │
     ├──────────────► Axone log export service (HTTP :9200)
     ├──────────────► CMS snapshot API
     ├──────────────► Prometheus
     ▼
 One .zip package  (manifest.json + one folder per service)
```

### Frontend

- **`App.jsx`** handles sign-in and the configurable **idle lock** (default 5 minutes,
  via `useIdleLock.js`). Locking only hides the UI; collections running on the
  backend keep going. The lock screen checks the password against a salted
  PBKDF2 hash kept in browser storage (`lib/passwordVerifier.js`). The plain
  password is never stored.
- **`Dashboard.jsx`** draws the collapsible side navigation and switches between pages,
  defaulting to **Environments** while keeping an active **Diagnostics** collection mounted
  in the background if you switch tabs.
- **Environments** (`pages/Environments.jsx`) calls `POST /api/environments/discover` to
  check cluster reachability, read cluster nodes/settings, and probe the platform `/24`
  subnet for Portrait Mobile devices and network topology.
- **Diagnostics** (`pages/Diagnostics.jsx` + `pages/diagnostics/`) is the main
  collection workflow, a 4-step wizard:
  1. **Connect**: calls `POST /api/environments/check` to confirm the cluster
     is reachable and credentials work.
  2. **Configure**: pick services and set per-service options (time ranges,
     Axone device/category, UMF RTI DDS domain, Netshoot capture scope, CMS options,
     Prometheus window, core dumps timeframe). Inputs are validated before you can move on.
  3. **Review**: summary of what will run.
  4. **Collect**: starts `POST /api/logs/packages`, polls
     `GET /api/logs/progress` for per-service progress bars, supports
     **Cancel** (`POST /api/logs/cancel`), offers the finished zip, and lets you jump
     directly into Log Analysis.
- **Log Analysis** and **Privacy Scan** analyze either a freshly collected package
  (`POST /api/analysis/packages/{package_id}`) or an uploaded zip
  (`POST /api/analysis/zip`, `POST /api/analysis/privacy`) and display reports for
  Kubernetes errors, Axone event breakdowns, Netshoot PCAP inventories, UMF RTI DDS
  summaries (with downloadable `discovery.xml`), and masked PHI/PII findings.
- **Resource Usage** (`pages/ResourceUsage.jsx`) polls `GET /api/resource-usage` every
  second to chart live CPU, memory, and network I/O of diagnostic pods and components,
  with session reset and JSON/CSV report exports.
- **Settings** (`pages/Settings.jsx`) stores user preferences—auto-lock timeout, platform
  IP, and default collection durations/scopes—in local storage (`lib/settings.js`).

### Desktop (Electron)

- **`desktop/src/main.js`** is a thin shell: one window, no preload, no IPC, no Node
  access in the renderer. It loads Vite during development and the bundled backend
  when packaged. `backgroundThrottling: false` keeps the idle lock accurate while the
  window is minimized.
- **`desktop/src/backend.js`** starts the backend on a free loopback port, waits for
  `/api/health`, writes the child's output to `<user-data>/backend.log`, and stops it
  on quit. The child also exits on stdin EOF, so a crashed app never leaves an
  orphaned backend.
- **[desktop/README.md](desktop/README.md)** covers the one-command dev loop,
  PyInstaller packaging, configuration variables, and CI releases.

### Backend

- **`app/main.py`** creates the FastAPI app and attaches one router per feature. On
  startup (`lifespan`), it starts the background resource-usage sampler and triggers
  `cms/reconciliation_service.py` to resume cleanup of any pending CMS snapshots left
  behind by a previous crash or restart. Each feature follows a consistent layout:
  `router.py` (HTTP endpoints) → `service.py` (logic) → `schemas.py` (Pydantic models),
  plus `config.py` / `collector.py` / `parsing.py` where needed.
- **`app/core/`** holds shared plumbing:
  - `k8s_client.py` loads the kubeconfig (or the in-cluster service account).
  - `job_exec.py` creates a Kubernetes Job, waits for it, reads its output, and
    **always deletes it afterwards**, so the customer system is left as it was.
    Jobs also set a TTL as a backstop in case the delete is missed.
  - `workdir.py` gives each collection a temporary directory.
- **`app/diagnostics/service.py`** is the orchestrator. For a package request it
  runs each selected service in turn, writes its output into a subfolder, and
  records progress in `log_collection/progress.py`. If one service fails, its
  error goes into the manifest and the **others still run**, so partial results
  are kept. It finishes by writing `manifest.json` (environment metadata, what
  was collected, errors) and zipping everything.
- **Collectors** (one per service):

  | Service | How it collects | Package folder |
  |---|---|---|
  | Container logs | Kubernetes API, optional previous-instance logs | `logs/<ns>/<pod>/<container>.log` |
  | UMF RTI | Job runs RTI Recording Service on a chosen DDS domain | `umf_rti/` |
  | Netshoot | Worker pod runs `tcpdump` in target pod/host network namespaces, uploads `.pcap` archives back | `netshoot/` |
  | Axone logs | Proxies the Axone export API (device or all devices, time range, category) | `axone/axone_<scope>_logs.csv` |
  | CMS | Triggers and downloads CMS snapshot archives via worker Job, with post-restart cleanup | `cms/` |
  | Core dumps | Node `/var/crash`, `/var/log/files`, and `/var/corefiles` in each running container, with checksums | `core-dumps/` |
  | Firewall | Job reads node firewall rules, parsed into a report | `firewall/` |
  | Prometheus | Exports metrics over a chosen time window | `prometheus/` |

- **`app/log_analysis/`** opens a package, runs four analyzers
  (`analyzers/kubernetes.py`, `analyzers/axone.py`, `analyzers/netshoot.py`,
  `analyzers/umf_rti.py`), attaches suggested fixes (`recommendations.py`), and
  scans text for PHI/PII patterns such as SSNs, emails, phone numbers, and keyed
  MRN, date-of-birth, or patient-name fields (`privacy.py`). Only masked examples
  are ever returned.
- **`app/resource_usage/`** polls the kubelet Summary API through the Kubernetes API
  server's node proxy (`/api/v1/nodes/<node>/proxy/stats/summary`) because
  `metrics-server` is unreliable on the MiniEdge, aggregating rolling CPU, memory,
  and network I/O metrics per diagnostic component.

### Main API endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness check |
| POST | `/api/environments/check` | Cluster reachability/auth |
| POST | `/api/environments/discover` | Cluster + LAN device discovery |
| POST | `/api/logs/packages` | Build a diagnostic package (used by the UI) |
| GET | `/api/logs/packages/{id}` | Download a built package |
| GET | `/api/logs/packages/{id}/netshoot-summary` | PCAP inventory summary for a package |
| GET | `/api/logs/packages/{id}/umf-rti-summary` | UMF RTI summary for a package |
| GET | `/api/logs/packages/{id}/umf-rti/discovery.xml` | Download UMF RTI discovery XML |
| GET | `/api/logs/zip` | Build and stream a package in one request |
| GET | `/api/logs/progress` | Per-service progress |
| POST | `/api/logs/cancel` | Cancel a running collection |
| GET | `/api/logs/demo.zip` | Simulated package for offline UI work |
| GET | `/api/logs/export` | Standalone Axone export (CSV/JSON) |
| GET | `/api/umf-rti/domains` | DDS domain options |
| GET | `/api/core-dumps` | List dumps without downloading |
| GET | `/api/firewall` | Firewall snapshot |
| POST | `/api/analysis/packages/{id}` | Analyze a freshly collected package |
| POST | `/api/analysis/zip` | Error summary of an uploaded package |
| POST | `/api/analysis/privacy` | PHI/PII scan of an uploaded package |
| GET | `/api/resource-usage` | Live CPU/memory/network metrics (also `/reset`, `/report.json`, `/report.csv`) |
| — | `/api/network/*` | Netshoot pod discovery, validation, and captures |

See [backend/README.md](backend/README.md) for per-endpoint details and
[backend/docs/log-export-api-guide.md](backend/docs/log-export-api-guide.md)
for the Axone API.

---

## What works & what doesn't

### ✅ What works

- **Guided 8-service diagnostic collection:** Field engineers can collect Kubernetes container logs, UMF RTI DDS captures, Netshoot `tcpdump` packet captures, Axone logs, CMS snapshots, node and container core dumps (with checksums), node firewall rules, and Prometheus metrics into one standardized `.zip` package containing `manifest.json`.
- **Live progress, cancellation, and partial-result preservation:** Real-time per-service progress polling, in-flight cancellation, and fault isolation—if one collector fails, its error is recorded in `manifest.json` while the remaining services still complete.
- **Automatic environment discovery & validation:** The Environments page checks cluster connectivity/auth, inspects k3s nodes and settings, and probes the local `/24` subnet via TCP/ARP to map nearby Portrait Mobile devices. Form inputs are validated across the Diagnostics wizard and Settings page.
- **Automated package analysis & privacy scanning:** Both uploaded `.zip` packages and freshly collected packages can be analyzed for Kubernetes errors, Axone event breakdowns, Netshoot PCAP inventories, and UMF RTI DDS summaries (with downloadable `discovery.xml`), alongside recommended corrective actions and masked PHI/PII detection.
- **Live resource usage monitoring:** Tracks CPU, memory, and network I/O of diagnostic pods/components every second via the kubelet Summary API proxy, with live charts and JSON/CSV report exports.
- **Automatic cleanup & CMS crash reconciliation:** Short-lived Kubernetes Jobs are deleted immediately after collection (with TTL backstops), and pending CMS snapshot cleanups are persisted and automatically resumed if the backend restarts mid-run.
- **Offline operation, idle lock & cross-platform desktop builds:** Runs completely offline on isolated hospital/lab networks, follows GE HealthCare styling, enforces a configurable inactivity lock (default 5 minutes) without interrupting running backend collections, and packages into Linux (AppImage) and Windows (NSIS) installers via Electron + PyInstaller.
- **Automated unit & API test suites:** Mocked `pytest` backend tests and `node --test` frontend tests run locally without a live cluster.

### ⚠️ Known limitations

- **Client-side sign-in only:** Authentication and lock-screen unlock currently use browser storage with a salted PBKDF2 hash rather than a backend identity service or user directory (`TODO`s in `frontend/src/App.jsx`).
- **Single-node assumptions for node-level Jobs:** Core dump, firewall, and UMF RTI Jobs are built for the single-node MiniEdge cluster (and UMF RTI defaults to `imagePullPolicy: Never` assuming the image is pre-loaded on the node); multi-node clusters require scheduling one Job per node and pulling from an accessible registry.
- **Best-effort LAN discovery:** Subnet discovery relies on TCP probes on a fixed set of ports (`6443, 22, 80, 443, 445, 3389`) and ARP neighbors on the platform's `/24` network, so devices blocking those ports or on other subnets may not appear, and inferred roles are heuristic.
- **Regex-based PHI/PII coverage:** The privacy scanner intentionally omits bare IP addresses (to avoid flooding reports with internal `10.x` cluster IPs) and unkeyed free-text names, so it does not detect all 18 HIPAA Safe Harbor identifiers without human review.
- **Laptop vs. in-cluster networking:** Running the backend on a laptop requires `kubectl port-forward` for cluster-internal services like Axone (and CMS if unreachable externally), since in-cluster DNS names only resolve from inside k3s.
- **Static resource guardrails:** CPU/memory limits and quotas are configured via Kubernetes manifests (`kubernetes/*.yaml`) and environment variables rather than per-run controls in the UI.
- **Single concurrent collection:** The in-memory progress tracker allows one active diagnostic collection per backend instance at a time.

### ❌ Not implemented yet

- **Audit logging:** `frontend/src/pages/AuditLog.jsx` is currently a placeholder stub not wired into the navigation drawer, and there is no persistent backend audit trail logging user actions and configuration changes.
- **Backend authentication & RBAC:** Real user login, session validation, and role-based access control integrated with GE HealthCare or hospital identity providers.
- **Interactive crash-recovery prompt across all collectors:** While CMS snapshots reconcile automatically on backend restart and Kubernetes Jobs have TTLs, there is no UI prompt asking the engineer whether to clean up or preserve orphaned Jobs/temp files after an unexpected crash across every collector.
- **Direct Grafana data export:** Prometheus metrics are collected, but exporting Grafana dashboards/panels directly is not implemented.

---

## What we would work on next

1. **Backend Authentication & Persistent Audit Log:** Replace the client-side sign-in flow with backend-verified authentication (supporting hospital/GEHC SSO or local service accounts) and record an append-only audit trail of sign-ins, configuration overrides, collections, and downloads exposed in the `AuditLog` page.
2. **Unified Crash-Recovery & Cleanup Prompts:** Extend the CMS pending-cleanup reconciliation pattern to track active Jobs and temporary workspaces for all collectors, prompting the engineer on reconnect to either clean up or preserve partial artifacts after an unexpected interruption.
3. **Multi-Node & Air-Gapped Registry Support:** Generalize node-scoped collectors (core dumps, firewall, UMF RTI) to schedule one Job per node and support configurable private/local container registries instead of assuming a single-node MiniEdge with pre-loaded images.
4. **Deeper Analysis & Expanded PHI/PII Detection:** Add automated `tshark`-based PCAP anomaly summaries, direct Grafana snapshot export, and broader HIPAA identifier detection (with configurable allowlists for internal cluster IPs).
5. **CI Hardening & End-to-End Cluster Tests:** Re-enable ESLint checks in `.github/workflows/desktop-build.yml` and add automated integration tests against a lightweight local `k3s`/`kind` cluster.
