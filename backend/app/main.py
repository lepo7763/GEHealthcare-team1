import os
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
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


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Sample from startup so collection Jobs are measured even if nobody has the
    # Resource Usage page open. RESOURCE_USAGE_AUTOSTART=0 turns this off.
    if os.environ.get("RESOURCE_USAGE_AUTOSTART", "1") != "0":
        get_sampler().start()
    yield
    get_sampler().stop()


def create_app() -> FastAPI:
    """Build the FastAPI application. The module-level `app` below is what uvicorn serves."""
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

    # Prototype page for the "Analyze Package" step at /analysis/. Served by the backend itself
    # so it works offline in the lab and needs no CORS setup; will move into the React frontend.
    app.mount(
        "/analysis",
        StaticFiles(directory=Path(__file__).parent / "log_analysis" / "static", html=True),
        name="analysis-ui",
    )

    return app


app = create_app()