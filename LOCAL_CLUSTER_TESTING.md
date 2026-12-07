# Local development and live Axone testing

This guide runs the frontend and backend on a Windows laptop. The backend reaches
Axone through the Kubernetes API of the device in your kubeconfig, so no
`kubectl port-forward` is needed.

## What runs where

Keep these two PowerShell terminals open during a test session:

| Terminal | Purpose |
|---|---|
| 1 | FastAPI backend on port 8000 |
| 2 | Vite frontend, normally on port 5173 |

The request path is:

```text
Browser -> Vite /api proxy -> FastAPI :8000 -> Kubernetes API :6443 (kubeconfig)
        -> service proxy -> Axone service pm/axone-log-export-tcp:9200
```

### Desktop app instead of two terminals

`cd desktop && npm run dev` starts both the backend and Vite for you and opens the
Electron window. Set `$env:KUBECONFIG` in the same PowerShell window first; the
launched backend inherits it. The packaged app, launched from the Start menu,
instead falls back to the default `%USERPROFILE%\.kube\config`.

## Prerequisites

- An authorized account on the edge host.
- Ethernet access to the edge host. The address used during this setup was
  `192.168.0.3`; use the current address if it changes.
- Python 3.13 or newer, Node.js/npm, and Git installed on Windows.
- The repository at
  `C:~\GEHealthcare-team1`.
- Permission to read the k3s kubeconfig and `get` on `services/proxy` in `pm`.

## One-time Windows setup

### 1. Install kubectl (optional, for troubleshooting)

```powershell
winget install -e --id Kubernetes.kubectl
```

Open a new PowerShell window and verify it:

```powershell
kubectl version --client
```

### 2. Copy the cluster kubeconfig

Use a separate file so an existing Kubernetes configuration is not replaced:

```powershell
New-Item -ItemType Directory -Force "$HOME\.kube" | Out-Null

ssh gehc@192.168.0.3 "sudo -n cat /etc/rancher/k3s/k3s.yaml" |
    Set-Content -Encoding utf8 "$HOME\.kube\gehc-k3s.yaml"
```

Restrict the file so only the current Windows user can read or modify it:

```powershell
icacls "$HOME\.kube\gehc-k3s.yaml" /inheritance:r /grant:r "${env:USERNAME}:(R,W)"
```

The original k3s file normally points to `127.0.0.1`, meaning the edge host
itself. Change only the kubeconfig server address to the Ethernet address:

```powershell
$configPath = "$HOME\.kube\gehc-k3s.yaml"
$edgeIp = "192.168.0.3"
$configText = Get-Content -Raw $configPath
$configText = $configText -replace 'server:\s+https://[^:]+:6443', "server: https://${edgeIp}:6443"
$configText | Set-Content -NoNewline -Encoding utf8 $configPath
```

Select this kubeconfig for the current PowerShell window:

```powershell
$env:KUBECONFIG = "$HOME\.kube\gehc-k3s.yaml"
```

Verify cluster access:

```powershell
kubectl config view --minify
kubectl get nodes
kubectl -n pm get endpoints axone-log-export-tcp
```

The expected node is `Ready`, and the Axone endpoint should include port 9200.
An Endpoints deprecation warning from newer Kubernetes versions is harmless for
this test.

### What is the protected file?

`C:~\.kube\gehc-k3s.yaml` is a Kubernetes access file, commonly
called a kubeconfig. It tells `kubectl` where the cluster is and contains a
client certificate and private key that prove the user is allowed to access it.
In simple terms, it is both the cluster address and a login credential. Keep it
private, do not send it to anyone, and never commit it to Git.

## One-time project setup

### Backend

From PowerShell:

```powershell
cd C:~\GEHealthcare-team1\backend
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Python 3.14 may be used instead when installed.

### Frontend

```powershell
cd C:~\GEHealthcare-team1\frontend
npm ci
```

## Start a test session

### Terminal 1: backend

```powershell
cd C:~\GEHealthcare-team1\backend
.\.venv\Scripts\Activate.ps1
$env:KUBECONFIG = "$HOME\.kube\gehc-k3s.yaml"
Remove-Item Env:AXONE_LOG_EXPORT_URL -ErrorAction SilentlyContinue
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Set `KUBECONFIG` before starting Uvicorn. To use a different device, stop the
backend, point `KUBECONFIG` at that device's kubeconfig, and start it again.
Each device has its own certificates, so changing only the IP in another
device's kubeconfig will not work. An old `AXONE_LOG_EXPORT_URL` overrides the
kubeconfig route, which is why it is cleared above.

### Terminal 2: frontend

```powershell
cd C:~\GEHealthcare-team1\frontend
npm run dev
```

Open the URL printed by Vite, normally `http://localhost:5173`.

## Verify every layer

Use another local PowerShell terminal.

Check the backend and Vite proxy:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health
Invoke-RestMethod http://localhost:5173/api/health
```

Both should return `status: ok`. This proves the local applications work but
does not by itself prove Axone connectivity.

Check Axone through the Kubernetes API, without the backend (requires kubectl
and `$env:KUBECONFIG` set in this terminal):

```powershell
kubectl get --raw "/api/v1/namespaces/pm/services/axone-log-export-tcp:9200/proxy/getLogsByDate?startTimestamp=2026-10-25T13%3A00%3A00.000&endTimestamp=2026-10-25T13%3A01%3A00.000"
```

Check the same type of export through the backend:

```powershell
curl.exe -sS -o NUL -w "Backend HTTP %{http_code}; bytes=%{size_download}`n" "http://127.0.0.1:8000/api/logs/export?scope=all&format=json&startTimestamp=2026-10-25T13%3A00%3A00.000&endTimestamp=2026-10-25T13%3A01%3A00.000"
```

The first should print JSON and the second HTTP 200 before testing in the browser.

## Test the Axone Logs page

Start with:

- **All devices**
- **JSON**
- Event category left blank
- A known populated 5-15 minute historical interval
- Start and end times within the same clock hour

The UUID displayed as placeholder text in the one-device input is example data,
not a confirmed device on the cluster. Obtain a real device/source UUID from a
known record before testing one-device exports.

A successful download is not enough to prove the data is correct. Open the file
and confirm the expected UUID, description, category, severity, and timestamp.
An empty JSON array or header-only CSV is a successful but empty result.

## Stop the session

Press `Ctrl+C` in each of these terminals:

1. Frontend
2. Backend

The kubeconfig remains on disk for later sessions. The `$env:KUBECONFIG`
assignment applies only to the PowerShell process where it was set, so set it
again when opening a new backend terminal.

## Troubleshooting

- Backend `503`: the message says which step failed: the Kubernetes API was
  unreachable, the credentials or permissions were rejected, or the Axone
  service is not available on this device.
- Backend `502`: Axone returned a server-side failure.
- Backend `504`: the Axone request exceeded the backend's 60-second timeout.
- `x509` error from `kubectl`: stop and obtain a kubeconfig/certificate valid for
  the edge Ethernet address; do not disable TLS verification.
