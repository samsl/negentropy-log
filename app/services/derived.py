from __future__ import annotations

from collections.abc import Callable
from itertools import pairwise
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors import DUOLINGO_SOURCE
from app.connectors.base import MetricDraft
from app.models import MetricPoint
from app.services.ingestion import upsert_metric_point

Postprocessor = Callable[[Session, int], int]


def derive_duolingo_daily_xp(session: Session, account_id: int) -> int:
    """Derive daily XP from consecutive total-XP snapshots.

    The public Duolingo endpoint only exposes the current total XP. When no
    authoritative xp_summaries data exists for a date, snapshots on two
    consecutive local days are used to derive duolingo.xp_daily on the later
    day. Authoritative points (summaries imported with a JWT) are never
    overwritten by derived values.
    """

    snapshots = list(
        session.scalars(
            select(MetricPoint)
            .where(
                MetricPoint.account_id == account_id,
                MetricPoint.metric == "duolingo.total_xp",
            )
            .order_by(MetricPoint.local_date)
        )
    )

    existing_daily = session.scalars(
        select(MetricPoint).where(
            MetricPoint.account_id == account_id,
            MetricPoint.metric == "duolingo.xp_daily",
        )
    )
    authoritative_dates = {
        point.local_date
        for point in existing_daily
        if not (
            isinstance(point.details, dict)
            and point.details.get("derived") is True
        )
    }

    written = 0
    for previous, current in pairwise(snapshots):
        if (current.local_date - previous.local_date).days != 1:
            continue
        if current.local_date in authoritative_dates:
            continue

        delta = current.value - previous.value
        if delta < 0:
            continue

        details: dict[str, Any] = {
            "derived": True,
            "method": "day_over_day_total_xp",
            "previous_date": previous.local_date.isoformat(),
            "current_date": current.local_date.isoformat(),
            "previous_total_xp": previous.value,
            "current_total_xp": current.value,
            "previous_snapshot_at": (
                previous.details.get("snapshot_at")
                if isinstance(previous.details, dict)
                else None
            ),
            "current_snapshot_at": (
                current.details.get("snapshot_at")
                if isinstance(current.details, dict)
                else None
            ),
        }
        upsert_metric_point(
            session,
            account_id=account_id,
            draft=MetricDraft(
                metric="duolingo.xp_daily",
                local_date=current.local_date,
                value=delta,
                details=details,
            ),
        )
        written += 1

    return written


POSTPROCESSORS: dict[str, Postprocessor] = {
    DUOLINGO_SOURCE: derive_duolingo_daily_xp,
}


def get_postprocessor(source: str) -> Postprocessor | None:
    return POSTPROCESSORS.get(source)
