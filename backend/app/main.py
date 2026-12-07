import os
import sys
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from app.audit.router import router as audit_router
from app.health.router import router as health_router
from app.log_collection.router import router as logs_router
from app.network_diagnostics.router import router as network_router
from app.log_export.router import router as log_export_router
from app.environments.router import router as environments_router
from app.umf_rti.router import router as umf_rti_router
from app.log_analysis.router import router as analysis_router
from app.core_dumps.router import router as core_dumps_router
from app.firewall.router import router as firewall_router
from app.resource_usage.router import router as resource_usage_router
from app.resource_usage.sampler import get_sampler
from app.cms.pending_cleanup import list_pending_snapshots_for_retry
from app.cms.reconciliation_service import trigger_cms_reconciliation
from app.core.k8s_client import get_core_v1_api, get_batch_v1_api


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Start resource usage monitoring.
    if os.environ.get("RESOURCE_USAGE_AUTOSTART", "1") != "0":
        get_sampler().start()

    # Resume CMS snapshot cleanup after a backend restart.
    try:
        pending_snapshots = list_pending_snapshots_for_retry()

        if pending_snapshots:
            logging.info(
                "Resuming cleanup of %d pending CMS snapshots",
                len(pending_snapshots),
            )

            trigger_cms_reconciliation(
                get_core_v1_api(),
                get_batch_v1_api(),
            )

    except Exception:
        # CMS cleanup must not prevent the backend from starting.
        logging.exception(
            "Unable to resume pending CMS snapshot cleanup"
        )

    yield

    get_sampler().stop()


def _static_dir() -> Path:
    """The prototype analysis page's assets, also when frozen by PyInstaller."""
    candidates = [Path(__file__).parent / "log_analysis" / "static"]
    bundled_root = getattr(sys, "_MEIPASS", None)
    if bundled_root:
        candidates.append(Path(bundled_root) / "app" / "log_analysis" / "static")
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


def create_app(frontend_dir: str | None = None) -> FastAPI:
    """Build the FastAPI application.

    The module-level `app` below is what uvicorn serves. Pass `frontend_dir` (or set
    IOMT_FRONTEND_DIR) to serve the built React UI from the same origin as /api, which is
    how the desktop app avoids CORS and API base URLs.
    """
    served_ui = frontend_dir or os.environ.get("IOMT_FRONTEND_DIR")
    if served_ui:
        ui_directory = Path(served_ui).expanduser().resolve()
        if not (ui_directory / "index.html").is_file():
            raise RuntimeError(
                f"Frontend directory {ui_directory} has no index.html; "
                "run 'npm run build' in frontend/ first."
            )

    app = FastAPI(title="IoMT Analysis Tool", version="0.1.0", lifespan=lifespan)

    app.include_router(health_router)
    app.include_router(logs_router)
    app.include_router(network_router)
    app.include_router(log_export_router)
    app.include_router(environments_router)
    app.include_router(umf_rti_router)
    app.include_router(analysis_router)
    app.include_router(core_dumps_router)
    app.include_router(firewall_router)
    app.include_router(resource_usage_router)
    app.include_router(audit_router)

    # Prototype page for the "Analyze Package" step at /analysis/. Served by the backend itself
    # so it works offline in the lab and needs no CORS setup; will move into the React frontend.
    app.mount(
        "/analysis",
        StaticFiles(directory=_static_dir(), html=True),
        name="analysis-ui",
    )

    if served_ui:
        # Mounted last so /api/*, /analysis and the FastAPI docs keep winning. The React
        # app switches pages in state, so it needs no client-side routing fallback.
        app.mount("/", StaticFiles(directory=ui_directory, html=True), name="frontend")

    return app


app = create_app()