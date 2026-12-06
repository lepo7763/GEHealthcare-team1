# Desktop app (Electron)

A thin Electron shell around the same web app. In development it loads Vite; in a
packaged build it starts a frozen copy of the FastAPI backend and loads the UI from
that backend, so the page and the API share one origin and no CORS or API-base
settings are needed.

## Requirements

| Tool | Notes |
|---|---|
| Node.js 22.12+ and npm | Development and packaging |
| Python 3.14 | Backend and the PyInstaller build |
| `backend/requirements-build.txt` | Runtime dependencies plus PyInstaller |
| FUSE 2 (Linux only) | Only to run the AppImage normally. Arch: `fuse2`; Debian/Ubuntu: `libfuse2`. Without it, use `--appimage-extract-and-run` |

PyInstaller cannot cross-compile: the Windows installer must be built on Windows and
the Linux AppImage on Linux. CI does both.

## First-time setup

Follow the backend and frontend setup in the root README, then:

```bash
cd frontend && npm ci
cd ../desktop && npm ci --ignore-scripts

# Only for packaged builds, not for `npm run dev`:
cd ../backend && python -m pip install -r requirements-build.txt
```

## Development

```bash
cd desktop
npm run dev
```

That starts the backend on a free loopback port, starts Vite with `VITE_API_TARGET`
pointed at it, waits for both, and opens Electron on the Vite URL. Ctrl+C stops all
three processes. Extra arguments are passed to Electron, for example:

```bash
npm run dev -- --remote-debugging-port=9222
```

The browser workflow (`uvicorn` plus `npm run dev` in `frontend/`) still works
exactly as before.

## Packaged builds

```bash
cd desktop
npm run build:sidecar   # frontend build + PyInstaller + frozen-binary smoke test
npm run dist:linux      # -> dist/iomt-analysis-tool-linux-x86_64.AppImage
npm run dist:win        # -> dist/iomt-analysis-tool-win-x64.exe (on Windows)
```

`build:sidecar` writes `backend/dist/iomt-backend/` (an onedir freeze). `npm run dist`
builds for the host platform. Build outputs are gitignored.

To try the frozen backend with the development shell:

```bash
IOMT_BACKEND_BIN=../backend/dist/iomt-backend/iomt-backend npm start
```

`npm start` on its own runs the backend from the repo venv and loads
`frontend/dist`, so build the frontend first.

## Configuration

| Variable | Used by | Meaning |
|---|---|---|
| `IOMT_APP_URL` | main process | Load this URL instead of starting the backend. The dev loop sets it to Vite. |
| `IOMT_PYTHON` | dev loop, main process | Python executable for the unpackaged backend. |
| `IOMT_BACKEND_BIN` | main process | Run this backend binary instead of resolving one. |
| `IOMT_FRONTEND_DIR` | backend | Directory of the built UI to serve at `/`. |
| `KUBECONFIG` | backend | Cluster credentials, inherited by the spawned backend. Without it the Kubernetes client falls back to `~/.kube/config`. |
| `IOMT_WORK_DIR` | backend | Scratch space. The desktop shell points it at `<user-data>/packages`; standalone runs use `~/.cache/iomt-analysis-tool`. |

The shell keeps its state in Electron's user-data directory:

- Linux: `~/.config/IoMT Analysis Tool/`
- Windows: `%APPDATA%\IoMT Analysis Tool\`

`backend.log` (the spawned backend's stdout/stderr) and `packages/` live there. If
the backend cannot start, the app shows an error dialog with the log path.

A `KUBECONFIG` is only inherited when the app is launched from a shell that sets it.
Launching from the desktop icon falls back to `~/.kube/config`; a file picker is a
TODO.

## Continuous integration

[`../.github/workflows/desktop-build.yml`](../.github/workflows/desktop-build.yml)
builds both installers on pushes to `main`, on `v*` tags, and on manual runs, then
replaces the two files in the **desktop-latest** release. Feature-branch pushes do
not build, because Windows minutes count 2x on the private plan. The stable download
URLs are:

- `https://github.com/lepo7763/GEHealthcare-team1/releases/download/desktop-latest/iomt-analysis-tool-linux-x86_64.AppImage`
- `https://github.com/lepo7763/GEHealthcare-team1/releases/download/desktop-latest/iomt-analysis-tool-win-x64.exe`

To build without merging, push a throwaway tag and delete it afterwards:

```bash
git tag v0.1.0-preview
git push origin v0.1.0-preview
# later
git push --delete origin v0.1.0-preview
git tag -d v0.1.0-preview
```

Publishing needs write access to the repository. If it fails with 403, set
Settings -> Actions -> General -> Workflow permissions to "Read and write".

## Known limitations

- Installers are unsigned: Windows SmartScreen warns on first run, and the app uses
  the default Electron icon.
- No auto-update and no macOS build.
- The backend log is append-only (rotation is a TODO).
- Installers are large (about 160 MB on Linux, similar on Windows) because Electron
  and Python are both bundled.
