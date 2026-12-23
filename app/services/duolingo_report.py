from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors import DUOLINGO_SOURCE
from app.models import MetricPoint, SourceAccount


@dataclass(frozen=True)
class DuolingoMonthSummary:
    month: str
    active_days: int
    total_xp: float
    sessions: int
    learning_minutes: float


@dataclass(frozen=True)
class DuolingoYearSummary:
    year: int
    active_days: int
    streak_extended_days: int
    total_xp: float
    sessions: int
    learning_minutes: float
    current_streak: float | None
    current_streak_start_date: str | None
    current_streak_end_date: str | None
    longest_streak_in_year: int
    first_active_date: date | None
    last_active_date: date | None
    monthly: list[DuolingoMonthSummary]


def _safe_int(value: object) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def build_duolingo_year_summary(
    session: Session,
    *,
    year: int,
) -> DuolingoYearSummary:
    """Aggregate Duolingo daily history for one calendar year.

    Active days are days with positive daily XP. Sessions and learning time are
    read from xp_summaries provenance in each point's details and are zero for
    days that only have a derived value.
    """

    start_date = date(year, 1, 1)
    end_date = date(year, 12, 31)

    daily_points = list(
        session.scalars(
            select(MetricPoint)
            .join(SourceAccount, SourceAccount.id == MetricPoint.account_id)
            .where(
                SourceAccount.source == DUOLINGO_SOURCE,
                MetricPoint.metric == "duolingo.xp_daily",
                MetricPoint.local_date >= start_date,
                MetricPoint.local_date <= end_date,
            )
        )
    )

    day_xp: dict[date, float] = {}
    day_sessions: dict[date, int] = {}
    day_seconds: dict[date, int] = {}
    streak_extended_dates: set[date] = set()

    for point in daily_points:
        day_xp[point.local_date] = (
            day_xp.get(point.local_date, 0.0) + point.value
        )
        details = point.details if isinstance(point.details, dict) else {}
        day_sessions[point.local_date] = (
            day_sessions.get(point.local_date, 0)
            + _safe_int(details.get("num_sessions"))
        )
        day_seconds[point.local_date] = (
            day_seconds.get(point.local_date, 0)
            + _safe_int(details.get("total_session_seconds"))
        )
        if details.get("streak_extended") is True:
            streak_extended_dates.add(point.local_date)

    active_dates = sorted(
        day for day, xp in day_xp.items() if xp > 0
    )
    longest_streak = 0
    current_run = 0
    previous_active: date | None = None
    for active_date in active_dates:
        if previous_active is not None and (
            active_date - previous_active
        ).days == 1:
            current_run += 1
        else:
            current_run = 1
        longest_streak = max(longest_streak, current_run)
        previous_active = active_date

    totals_by_month: dict[str, dict[str, object]] = {}
    for day in sorted(day_xp):
        month_key = f"{day.year:04d}-{day.month:02d}"
        bucket = totals_by_month.setdefault(
            month_key,
            {
                "active_days": 0,
                "total_xp": 0.0,
                "sessions": 0,
                "seconds": 0,
            },
        )
        if day_xp[day] > 0:
            bucket["active_days"] = int(bucket["active_days"]) + 1
        bucket["total_xp"] = float(bucket["total_xp"]) + day_xp[day]
        bucket["sessions"] = int(bucket["sessions"]) + day_sessions.get(day, 0)
        bucket["seconds"] = int(bucket["seconds"]) + day_seconds.get(day, 0)

    monthly = [
        DuolingoMonthSummary(
            month=month_key,
            active_days=int(bucket["active_days"]),
            total_xp=float(bucket["total_xp"]),
            sessions=int(bucket["sessions"]),
            learning_minutes=round(int(bucket["seconds"]) / 60, 1),
        )
        for month_key, bucket in sorted(totals_by_month.items())
    ]

    latest_streak = session.scalar(
        select(MetricPoint)
        .join(SourceAccount, SourceAccount.id == MetricPoint.account_id)
        .where(
            SourceAccount.source == DUOLINGO_SOURCE,
            MetricPoint.metric == "duolingo.current_streak",
        )
        .order_by(
            MetricPoint.local_date.desc(),
            MetricPoint.updated_at.desc(),
        )
        .limit(1)
    )
    streak_details = (
        latest_streak.details
        if latest_streak is not None and isinstance(latest_streak.details, dict)
        else {}
    )

    total_seconds = sum(day_seconds.values())
    return DuolingoYearSummary(
        year=year,
        active_days=len(active_dates),
        streak_extended_days=len(streak_extended_dates),
        total_xp=sum(day_xp.values()),
        sessions=sum(day_sessions.values()),
        learning_minutes=round(total_seconds / 60, 1),
        current_streak=(
            latest_streak.value if latest_streak is not None else None
        ),
        current_streak_start_date=streak_details.get("streak_start_date"),
        current_streak_end_date=streak_details.get("streak_end_date"),
        longest_streak_in_year=longest_streak,
        first_active_date=active_dates[0] if active_dates else None,
        last_active_date=active_dates[-1] if active_dates else None,
        monthly=monthly,
    )
