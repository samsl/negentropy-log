from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    duolingo,
    events,
    ingest,
    media,
    meta,
    metrics,
    myactivitylog,
    sources,
    sync_runs,
)

api_router = APIRouter()
api_router.include_router(sources.router)
api_router.include_router(sync_runs.router)
api_router.include_router(metrics.metrics_router)
api_router.include_router(metrics.summary_router)
api_router.include_router(events.router)
api_router.include_router(meta.router)
api_router.include_router(duolingo.router)
api_router.include_router(ingest.router)
api_router.include_router(media.router)
api_router.include_router(myactivitylog.router)
