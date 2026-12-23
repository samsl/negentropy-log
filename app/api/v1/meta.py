from __future__ import annotations

from fastapi import APIRouter

from app.metrics import list_metrics
from app.schemas import MetricDefinitionOut

router = APIRouter(prefix="/meta", tags=["meta"])


@router.get("/metrics", response_model=list[MetricDefinitionOut])
def list_metric_definitions() -> list:
    return list_metrics()
