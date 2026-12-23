from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.metrics import get_metric
from app.models import ActivityEvent, MetricPoint, SourceAccount


@dataclass(frozen=True)
class SummaryMetric:
    metric: str
    label: str
    unit: str
    aggregation: str
    value: float
    as_of: date | None = None


def resolve_date_range(
    *,
    date_from: date | None,
    date_to: date | None,
    tz: ZoneInfo,
) -> tuple[date, date]:
    if date_to is None:
        date_to = datetime.now(tz).date()
    if date_from is None:
        date_from = date_to - timedelta(days=29)
    if date_from > date_to:
        raise ValueError("from must be earlier than or equal to to")
    return date_from, date_to


def fetch_metric_points(
    session: Session,
    *,
    metrics: list[str] | None,
    date_from: date,
    date_to: date,
    source: str | None = None,
) -> list[MetricPoint]:
    if metrics:
        for metric in metrics:
            get_metric(metric)

    statement = (
        select(MetricPoint)
        .where(
            MetricPoint.local_date >= date_from,
            MetricPoint.local_date <= date_to,
        )
        .order_by(MetricPoint.metric, MetricPoint.local_date)
    )
    if metrics:
        statement = statement.where(MetricPoint.metric.in_(metrics))
    if source:
        statement = statement.join(
            SourceAccount, SourceAccount.id == MetricPoint.account_id
        ).where(SourceAccount.source == source)

    return list(session.scalars(statement))


def fetch_events(
    session: Session,
    *,
    kind: str | None,
    date_from: date,
    date_to: date,
    source: str | None = None,
    limit: int = 100,
) -> list[ActivityEvent]:
    statement = (
        select(ActivityEvent)
        .where(
            ActivityEvent.local_date >= date_from,
            ActivityEvent.local_date <= date_to,
        )
        .order_by(ActivityEvent.occurred_at.desc(), ActivityEvent.id.desc())
        .limit(limit)
    )
    if kind:
        statement = statement.where(ActivityEvent.kind == kind)
    if source:
        statement = statement.join(
            SourceAccount, SourceAccount.id == ActivityEvent.account_id
        ).where(SourceAccount.source == source)

    return list(session.scalars(statement))


def build_summary(
    session: Session,
    *,
    date_from: date,
    date_to: date,
    source: str | None = None,
    metrics: list[str] | None = None,
) -> list[SummaryMetric]:
    points = fetch_metric_points(
        session,
        metrics=metrics,
        date_from=date_from,
        date_to=date_to,
        source=source,
    )
    grouped: dict[str, list[MetricPoint]] = {}
    for point in points:
        grouped.setdefault(point.metric, []).append(point)

    results: list[SummaryMetric] = []
    for metric_name in sorted(grouped):
        definition = get_metric(metric_name)
        metric_points = grouped[metric_name]
        if definition.aggregation == "flow":
            value = sum(point.value for point in metric_points)
            as_of = None
        else:
            latest = metric_points[-1]
            value = latest.value
            as_of = latest.local_date
        results.append(
            SummaryMetric(
                metric=metric_name,
                label=definition.label,
                unit=definition.unit,
                aggregation=definition.aggregation,
                value=value,
                as_of=as_of,
            )
        )
    return results
