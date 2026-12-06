# IoMT Analysis Tool — Backend

FastAPI service for the IoMT Analysis Tool. It currently exposes:

- `GET /api/health` — liveness/readiness.
- `POST /api/environments/check` — Kubernetes reachability/authentication check.
- `GET /api/logs/zip` — one diagnostic package from the selected services:
  `container-logs`, `umf-rti`, `axone-logs`, `core-dumps` and `firewall`.
- `GET /api/logs/progress` — per-service progress for the running collection.
- `GET /api/logs/demo.zip` — simulated package for UI development.
- `GET /api/logs/export` — standalone Axone system log export in CSV or JSON.
- `GET /api/umf-rti/domains` — DDS domain options for the UMF RTI capture.
- `GET /api/core-dumps` — core/crash dump files on the node and in containers,
  without downloading them.
- `GET /api/firewall` — current node firewall snapshot and report.
- `POST /api/analysis/zip` and `POST /api/analysis/privacy` — error summary and
  PHI/PII scan of a collected package.
- `/api/network/*` — Netshoot pod discovery and demo packet capture.

## Requirements

- **Python 3.14** (any recent Python3 version should work, but 3.14 is ideal so everyone has the same version)
- **venv + pip**
- `kubectl` access to the cluster for live collection
- **JDK 17+** if the setup helper needs to build the UMF RTI collector JAR

## Setup

Run from inside `backend/`:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run the dev server

Run from inside `backend/`:

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

## Desktop entrypoint

The Electron app starts the backend through `iomt_desktop.py`. Run it from inside
`backend/`:

```bash
python -m iomt_desktop --port 8000 [--frontend-dir ../frontend/dist] [--watch-stdin]
```

`--frontend-dir` serves the built React app at `/` from the same origin as the API,
which is what the packaged app uses. `--watch-stdin` makes the process exit when its
parent closes stdin, so a crashed desktop app cannot leave an orphaned backend.

A dependency-free build (no Python required on the target machine) comes from the
PyInstaller spec:

```bash
python -m pip install -r requirements-build.txt
python -m PyInstaller --noconfirm --clean --distpath dist --workpath build iomt-backend.spec
```

`desktop/scripts/build-sidecar.mjs` wraps those steps and smoke-tests the result.
PyInstaller cannot cross-compile: build Windows on Windows and Linux on Linux.

## Run the tests

Run from inside `backend/`:

```bash
pytest
```

The tests mock both the CoreV1 and BatchV1 clients and do not require a live
cluster.

## Container log collection

`GET /api/logs/zip` historically collected every container log in the cluster
and returned a zip with `manifest.json` and `logs/<namespace>/<pod>/<container>.log`.
That behavior is preserved. `include_previous=true` also fetches the previous
instance log for containers whose restart count is greater than zero.

## Core and crash dump collection

The `core-dumps` service collects from three places. Its optional time filter
defaults to "any time", which collects everything.

| Source | Location in the package |
|---|---|
| Node `/var/crash` (every file, recursively) | `core-dumps/var-crash/...` |
| Node `/var/log/files` (`core.*` and coredump PVC folders) | `core-dumps/var-log-files/...` |
| `/var/corefiles` in each running application container | `core-dumps/containers/<namespace>/<pod>/<container>/...` |

`core-dumps/core_dumps.json` records each file's origin and checksum, and what
happened with each container. These are not collected:

- Containers that aren't running (`not_running`), since they can't be exec'd
  into.
- Containers without a shell (`no_shell`), such as distroless images. The
  container also needs `find`, `stat`, `sha256sum` and `cat`.
- Symlinks, which are listed in the summary and never followed.

The node files need no extra permissions beyond the collector Job. Container
files need `pods/exec` in every namespace:
`kubectl apply -f kubernetes/core-dump-rbac.yaml` (read the note in that file
first). The collector Job creates an empty `/var/crash` on a node that doesn't
have one. Set `CORE_DUMP_CRASH_DIR` if the crash directory is elsewhere.

## Directory Structure

This repository groups all parts of a certain feature under folders titled with
that feature name. The container log routing/schemas/service live in
`log_collection`; the UMF RTI Job/QoS logic lives in `umf_rti`; the
cross-service zip/manifest orchestration lives in `diagnostics`. Routers are
attached to the app in `main.py`.

## Axone log export

In the UI, Axone logs are one of the tools in the Diagnostics workflow. Select
**Axone Logs** in the Configure step and use **Edit** to choose one device or all
devices, the local start and end time, and an optional integer event category.
Category names are not mapped to codes; confirm codes with the team. A
device/source UUID identifies an Axone device, not a pod or container name.

The frontend sends these filters to `GET /api/logs/zip` as `axone_scope`,
`axone_device_uuid`, `axone_start_timestamp`, `axone_end_timestamp` and
`axone_event_category`, and the export is added to the package as
`axone/axone_<scope>_logs.csv`. The filters are validated before collection
starts, so a bad range fails fast instead of after the other services run.

`GET /api/logs/export` is still available as a standalone API for scripts and
testing; it also supports JSON. Both paths forward to the appropriate one of the
eight endpoints in the [Axone API guide](docs/log-export-api-guide.md).

No port-forward is needed. The backend picks its route automatically:

| Backend runs | Route to Axone |
|---|---|
| Outside the cluster (laptop) | Kubernetes API service proxy on port 6443, using the kubeconfig |
| As a pod in the cluster | `http://axone-log-export-tcp.pm.svc.cluster.local:9200` |
| Anywhere, with `AXONE_LOG_EXPORT_URL` set | That base URL (scheme, host and port only) |

Outside the cluster, Axone logs come from whichever device the active kubeconfig
points to, like the other Kubernetes-based tools. The IP typed in the Connect
step is only probed for reachability; it does not select the device. Leave
`AXONE_LOG_EXPORT_URL` unset unless you need to override the route.

The kubeconfig user needs `get` on `services/proxy` in the `pm` namespace. The
default k3s admin kubeconfig already has it; a restricted one needs:

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: axone-log-proxy
  namespace: pm
rules:
  - apiGroups: [""]
    resources: ["services/proxy"]
    resourceNames: ["axone-log-export-tcp:9200"]
    verbs: ["get"]
```

Example standalone request:

```text
GET /api/logs/export?scope=device&format=csv&deviceuuid=d4e5f6a7-1234-5678-9abc-def012345678&startTimestamp=2024-01-15T09:00:00.000&endTimestamp=2024-01-15T09:45:00.000
```

- `scope`: `device` (default) or `all`; device scope requires `deviceuuid`.
- `format`: `csv` (default) or `json`; both return a file download.
- `startTimestamp` and `endTimestamp`: local timestamps with seconds and optional
  millisecond precision, without a timezone suffix. End must be strictly later.
- One device: maximum 7 days. All devices: maximum 1 hour and matching hour
  components on both timestamps.
- `eventCategory`: optional integer; omit it for all events. Zero is a valid
  integer input; the upstream service determines which codes it recognizes.

Validation errors return a useful message. Upstream failures return 502,
connection failures 503, and timeouts 504. Each upstream request has a 60-second
timeout. Downloads are not cached.

## Kubernetes Cluster Authentication

Any feature that connects to the Kubernetes cluster requires Kubernetes API
authentication. For local access, SSH into the MiniEdge in Morgridge Hall and
copy `/etc/rancher/k3s/k3s.yaml` to your local machine's `~/.kube/config` file.
**Do not push this file to the GitHub repository because it contains unencrypted
credentials.** Axone log export uses the same kubeconfig.
