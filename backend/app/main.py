from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, integrations, memory, projects, requirements, sources, srs, system
from app.config import get_settings
from app.errors import install_error_handlers
from app.logging_setup import configure_logging, configure_telemetry
from app.services import ingestion, srs_jobs  # noqa: F401 - register job handlers


@asynccontextmanager
async def lifespan(_: FastAPI):  # noqa: ANN202
    configure_logging()
    yield


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="AI SRS Generator with Memory", version="1.0.0", lifespan=lifespan,
                  docs_url=None if s.is_production else "/docs", redoc_url=None, openapi_url="/api/openapi.json")
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origin_list, allow_credentials=False,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Authorization", "Content-Type"])
    install_error_handlers(app)
    system.install_metrics(app)
    for r in (system.router, auth.router, projects.router, sources.router, requirements.router, memory.router,
              srs.router, integrations.router):
        app.include_router(r)
    configure_telemetry(app)
    return app


app = create_app()
