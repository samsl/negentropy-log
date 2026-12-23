from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.metrics import get_metric
from app.schemas import MetricPointOut, SummaryMetricOut, SummaryOut
from app.services.stats import build_summary, fetch_metric_points, resolve_date_range

metrics_router = APIRouter(prefix="/metrics", tags=["metrics"])
summary_router = APIRouter(prefix="/summary", tags=["stats"])


def _resolve_date_range(date_from: date | None, date_to: date | None) -> tuple[date, date]:
    try:
        return resolve_date_range(
            date_from=date_from,
            date_to=date_to,
            tz=get_settings().tzinfo,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@metrics_router.get("", response_model=list[MetricPointOut])
def list_metric_points(
    metric: list[str] | None = Query(default=None),
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    source: str | None = None,
    session: Session = Depends(get_db),
) -> list[MetricPointOut]:
    start, end = _resolve_date_range(date_from, date_to)
    try:
        points = fetch_metric_points(
            session,
            metrics=metric,
            date_from=start,
            date_to=end,
            source=source,
        )
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return list(points)


@summary_router.get("", response_model=SummaryOut)
def summary(
    metric: list[str] | None = Query(default=None),
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    source: str | None = None,
    session: Session = Depends(get_db),
) -> SummaryOut:
    start, end = _resolve_date_range(date_from, date_to)
    if metric:
        try:
            for metric_name in metric:
                get_metric(metric_name)
        except KeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    summary_metrics = build_summary(
        session,
        date_from=start,
        date_to=end,
        source=source,
        metrics=metric,
    )
    return SummaryOut(
        date_from=start,
        date_to=end,
        metrics=[SummaryMetricOut.model_validate(item) for item in summary_metrics],
    )
