"""FastAPI entry point for taskboard54-api."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel

from . import __version__
from .logging_config import configure_logging
from .metrics import MetricsMiddleware
from .task_store import StorageUnavailableError, TaskStore
from .tasks_api import router as tasks_router
from .tracing import configure_tracing, tracing_enabled

configure_logging(level=os.environ.get("LOG_LEVEL", "INFO"))
if tracing_enabled():
    configure_tracing()

log = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Create the task table at startup; an unreachable database does not stop the service."""
    try:
        await run_in_threadpool(application.state.task_store.ensure_schema)
    except StorageUnavailableError as exc:
        log.warning("task_storage_unavailable", error=type(exc).__name__)
    yield


app = FastAPI(title="taskboard54-api", version=__version__, lifespan=lifespan)
app.add_middleware(MetricsMiddleware)
app.state.task_store = TaskStore.from_env()
if app.state.task_store.database_url is None:
    log.warning("database_url_missing")
app.include_router(tasks_router)
if tracing_enabled():
    FastAPIInstrumentor.instrument_app(app)


class HealthResponse(BaseModel):
    status: str


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Liveness probe — returns 200 as long as the process is responding."""
    return HealthResponse(status="ok")


@app.get("/ready", response_model=HealthResponse)
def ready(request: Request) -> HealthResponse | JSONResponse:
    """Readiness probe — 200 when the task database answers, else 503."""
    try:
        request.app.state.task_store.ping()
    except StorageUnavailableError as exc:
        log.warning("task_storage_unavailable", error=type(exc).__name__)
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return HealthResponse(status="ready")


@app.get("/ping")
def ping() -> dict[str, str]:
    """Simple ping endpoint."""
    return {"pong": "taskboard54-api"}


@app.get("/metrics")
def metrics() -> Response:
    """Prometheus scrape endpoint."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
