from __future__ import annotations

import ipaddress
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.v1.router import api_router
from app.scheduler import create_scheduler
from app.schemas import HealthOut


@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler = create_scheduler()
    if scheduler is not None:
        scheduler.start()
        app.state.scheduler = scheduler
    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)


app = FastAPI(
    title="negentropy-log",
    version="0.1.0",
    lifespan=lifespan,
)
app.include_router(api_router, prefix="/api/v1")


@app.middleware("http")
async def restrict_remote_api(request: Request, call_next):
    """Allow non-loopback clients only the health ingest/workout compatibility routes."""
    host = request.client.host if request.client else ""
    is_local = host in {"testclient", "testserver", "localhost"}
    if not is_local:
        try:
            is_local = ipaddress.ip_address(host).is_loopback
        except ValueError:
            is_local = False
    remote_allowed = (
        request.url.path.startswith("/api/v1/ingest/")
        or request.url.path.startswith("/api/v1/workouts")
        or request.url.path == "/api/health"
    )
    if not is_local and not remote_allowed:
        return JSONResponse(status_code=404, content={"detail": "Not Found"})
    return await call_next(request)


@app.get("/healthz", response_model=HealthOut)
def healthz() -> HealthOut:
    return HealthOut(status="ok")


@app.get("/api/health")
def myactivitylog_health() -> dict[str, str]:
    return {"status": "ok"}
