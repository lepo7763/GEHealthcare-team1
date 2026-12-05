# IoMT Analysis Tool — GE HealthCare Capstone (Team 1)

**Repository:** https://github.com/lepo7763/GEHealthcare-team1

The IoMT Analysis Tool is a web application that helps a field engineer collect
diagnostic data from a GE HealthCare **Portrait Mobile** system, without needing
to know Kubernetes or the platform internals. The engineer signs in, picks the
diagnostics they want (container logs, UMF RTI DDS capture, Netshoot packet
capture, Axone logs, CMS snapshot, core dumps, firewall rules, Prometheus
metrics), watches progress live, and downloads one standardized `.zip` package
for the engineering team. The tool can also analyze a package for errors and
scan it for patient/personal data (PHI/PII) before it is shared.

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
│   │   ├── main.py           Creates the app and attaches every router
│   │   ├── core/             Shared Kubernetes client, Job runner, temp work dirs
│   │   ├── diagnostics/      Orchestrates selected services into one zip package
│   │   ├── log_collection/   /api/logs/* endpoints, container logs, live progress
│   │   ├── umf_rti/          UMF RTI (DDS) capture Job
│   │   ├── network_diagnostics/  Netshoot pod discovery + tcpdump captures
│   │   ├── log_export/       Axone log export proxy
│   │   ├── cms/              CMS snapshot collector
│   │   ├── core_dumps/       Core/crash dump discovery and collection
│   │   ├── firewall/         Node firewall snapshot + report
│   │   ├── prometheus/       Prometheus metrics export
│   │   ├── log_analysis/     Error summary, recommendations, PHI/PII scan
│   │   ├── environments/     Cluster reachability/auth check
│   │   └── health/           /api/health
│   ├── tests/                pytest suite (mocks the Kubernetes API)
│   ├── docs/                 Axone log export API guide
│   ├── Dockerfile            Backend image
│   └── Dockerfile.netshoot-worker   Netshoot-based capture worker image
├── frontend/                 React 19 + Vite UI
│   ├── src/
│   │   ├── App.jsx           Sign-in, idle lock, routing to Dashboard
│   │   ├── Dashboard.jsx     Side navigation + page switcher
│   │   ├── pages/            One file per page (Diagnostics, Log Analysis, ...)
│   │   │   ├── diagnostics/  4-step wizard: Connect → Configure → Review → Collect
│   │   │   └── logAnalysis/  Zip upload and analysis report views
│   │   └── lib/              Settings, time helpers, password verifier
│   └── tests/                node --test unit tests
├── desktop/                  Electron shell + installers (README inside)
│   ├── src/                  Main process, backend supervision
│   ├── scripts/              One-command dev loop, PyInstaller build
│   └── electron-builder.yml  AppImage (Linux) and NSIS (Windows) packaging
├── kubernetes/               Namespaces, quotas, RBAC, backend Deployment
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
git clone https://github.com/lepo7763/GEHealthcare-team1.git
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
   export AXONE_LOG_EXPORT_URL=http://127.0.0.1:9200   # set before starting uvicorn
   ```
5. For core dumps inside containers, apply the RBAC once (read the note in the
   file first): `kubectl apply -f kubernetes/core-dump-rbac.yaml`.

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
npm test            # 56 unit tests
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

### Optional: run the backend inside the cluster

Some services (Axone, Netshoot artifact upload) work best when the backend runs
as a pod, because only pods can reach in-cluster service DNS. Build the image
from `backend/Dockerfile` and apply
[`kubernetes/network-backend-deployment.yaml`](kubernetes/network-backend-deployment.yaml),
which creates the service account, RBAC and Deployment in `iomt-integration`.

---

## Overview of how the code works

### Big picture

```
 Browser (React UI)
     │  /api/*
     ▼
 FastAPI backend ──────────────► Kubernetes API (k3s on the MiniEdge)
     │                              │
     │                              ├─ reads pod/container logs
     │                              ├─ launches short-lived Jobs (UMF RTI,
     │                              │   core dumps, firewall, Netshoot capture)
     │                              └─ execs into containers (/var/corefiles)
     │
     ├──────────────► Axone log export service (HTTP :9200)
     ├──────────────► Prometheus
     ▼
 One .zip package  (manifest.json + one folder per service)
```

### Frontend

- **`App.jsx`** handles sign-in and the **5-minute idle lock**
  (`useIdleLock.js`). Locking only hides the UI. Collections running on the
  backend keep going. The lock screen checks the password against a salted
  PBKDF2 hash kept in browser storage (`lib/passwordVerifier.js`). The plain
  password is never stored.
- **`Dashboard.jsx`** draws the side navigation and switches between pages.
- **Diagnostics** (`pages/Diagnostics.jsx` + `pages/diagnostics/`) is the main
  workflow, a 4-step wizard:
  1. **Connect**: calls `POST /api/environments/check` to confirm the cluster
     is reachable and the credentials work.
  2. **Configure**: pick services and set per-service options (time ranges,
     Axone device/category, UMF RTI DDS domain, Netshoot capture scope, ...).
     Inputs are validated before you can move on.
  3. **Review**: summary of what will run.
  4. **Collect**: starts `POST /api/logs/packages`, polls
     `GET /api/logs/progress` for a per-service progress bar, supports
     **Cancel** (`POST /api/logs/cancel`), then offers the finished zip.
- **Log Analysis** and **Privacy Scan** upload a zip to
  `POST /api/analysis/zip` / `POST /api/analysis/privacy` and show the reports
  (Kubernetes errors, Axone event breakdown, masked PHI/PII findings).
- **Settings** stores user preferences such as the platform IP in local
  storage (`lib/settings.js`).

### Desktop (Electron)

- **`desktop/src/main.js`** is a thin shell: one window, no preload, no IPC, no Node
  access in the renderer. It loads Vite during development and the bundled backend
  when packaged. `backgroundThrottling: false` keeps the 5-minute idle lock accurate
  while the window is minimized.
- **`desktop/src/backend.js`** starts the backend on a free loopback port, waits for
  `/api/health`, writes the child's output to `<user-data>/backend.log`, and stops it
  on quit. The child also exits on stdin EOF, so a crashed app never leaves an
  orphaned backend.
- **[desktop/README.md](desktop/README.md)** covers the one-command dev loop,
  PyInstaller packaging, the configuration variables, and the CI release.

### Backend

- **`app/main.py`** creates the FastAPI app and attaches one router per feature.
  Each feature lives in its own folder with the same pattern:
  `router.py` (HTTP endpoints) → `service.py` (logic) → `schemas.py`
  (Pydantic models), plus `config.py` / `collector.py` / `parsing.py` where
  needed.
- **`app/core/`** holds shared plumbing:
  - `k8s_client.py` loads the kubeconfig (or the in-cluster service account).
  - `job_exec.py` creates a Kubernetes Job, waits for it, reads its output and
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
  | UMF RTI | Job runs RTI Recording Service on a chosen DDS domain | `umf-rti/` |
  | Netshoot | Worker pod runs `tcpdump` in target pod/host network namespaces, uploads `.pcap` files back | `netshoot/` |
  | Axone logs | Proxies the Axone export API (device or all devices, time range, category) | `axone/axone_<scope>_logs.csv` |
  | CMS | Snapshot of CMS configuration/state | `cms/` |
  | Core dumps | Node `/var/crash`, `/var/log/files`, and `/var/corefiles` in each running container, with checksums | `core-dumps/` |
  | Firewall | Job reads node firewall rules, parsed into a report | `firewall/` |
  | Prometheus | Exports metrics over a chosen time window | `prometheus/` |

- **`app/log_analysis/`** opens a package, runs analyzers
  (`analyzers/kubernetes.py`, `analyzers/axone.py`), adds suggested fixes
  (`recommendations.py`), and scans text for PHI/PII patterns such as SSNs,
  emails, phone numbers, and keyed MRN or date-of-birth fields (`privacy.py`).
  Only masked examples are ever returned.

### Main API endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness check |
| POST | `/api/environments/check` | Cluster reachability/auth |
| POST | `/api/logs/packages` | Build a package (used by the UI) |
| GET | `/api/logs/packages/{id}` | Download a built package |
| GET | `/api/logs/zip` | Build and stream a package in one request |
| GET | `/api/logs/progress` | Per-service progress |
| POST | `/api/logs/cancel` | Cancel a running collection |
| GET | `/api/logs/demo.zip` | Simulated package for UI work |
| GET | `/api/logs/export` | Standalone Axone export (CSV/JSON) |
| GET | `/api/umf-rti/domains` | DDS domain options |
| GET | `/api/core-dumps` | List dumps without downloading |
| GET | `/api/firewall` | Firewall snapshot |
| POST | `/api/analysis/zip` | Error summary of a package |
| POST | `/api/analysis/privacy` | PHI/PII scan of a package |
| — | `/api/network/*` | Netshoot discovery and captures |

See [backend/README.md](backend/README.md) for per-endpoint details and
[backend/docs/log-export-api-guide.md](backend/docs/log-export-api-guide.md)
for the Axone API.

---

## What works & what doesn't

### ✅ What works

_TBD_

### ⚠️ Known limitations

_TBD_

### ❌ Not implemented yet

_TBD_

---

## What we would work on next

_TBD_
