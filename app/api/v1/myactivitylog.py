from __future__ import annotations

import re
import secrets
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.models import ActivityEvent, SourceAccount
from app.schemas import (
    AppleHealthWorkoutIn,
    MyActivityLogImportResult,
    MyActivityLogWorkoutIn,
)
from app.services.apple_health_push import ingest_apple_health_workouts

router = APIRouter(tags=["myactivitylog"])


def _verify_token(
    settings: Settings,
    x_api_key: str | None,
    x_ingest_token: str | None,
) -> None:
    expected = (settings.apple_health_ingest_token or "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Apple Health ingest is disabled: APPLE_HEALTH_INGEST_TOKEN is not set",
        )
    supplied = x_api_key or x_ingest_token
    if not supplied or not secrets.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Invalid API key")


def _to_workout(item: MyActivityLogWorkoutIn) -> AppleHealthWorkoutIn:
    source_name = "MyActivityLog"
    if item.metadata:
        device = item.metadata.get("device")
        if isinstance(device, str) and device.strip():
            source_name = device.strip()
    return AppleHealthWorkoutIn(
        uuid=item.id,
        type=item.activity_type,
        start=item.start_date,
        end=item.end_date,
        energy_kcal=item.total_energy_kcal,
        distance_m=item.total_distance_meters,
        source_name=source_name,
    )


@router.post("/workouts", status_code=201, response_model=MyActivityLogImportResult)
def upload_myactivitylog_workouts(
    payload: MyActivityLogWorkoutIn | list[MyActivityLogWorkoutIn],
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    x_ingest_token: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_db),
) -> MyActivityLogImportResult:
    _verify_token(settings, x_api_key, x_ingest_token)
    items = payload if isinstance(payload, list) else [payload]
    if not items:
        raise HTTPException(status_code=422, detail="At least one workout is required")
    try:
        ingest_apple_health_workouts(
            session,
            workouts=[_to_workout(item) for item in items],
            settings=settings,
            triggered_by="myactivitylog",
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return MyActivityLogImportResult(
        status="imported",
        imported=len(items),
        updated=0,
        skipped=0,
        failed=0,
    )


def _snake_type(value: str) -> str:
    base = (value or "").removeprefix("HKWorkoutActivityType")
    if not base:
        return "other"
    value_with_underscores = re.sub(r"(?<!^)(?=[A-Z])", "_", base).lower()
    return value_with_underscores or "other"


def _number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _event_end(event: ActivityEvent) -> datetime:
    details = event.details or {}
    ended_raw = details.get("ended_at")
    if isinstance(ended_raw, str):
        try:
            ended_at = datetime.fromisoformat(ended_raw)
            if ended_at.tzinfo is None:
                ended_at = ended_at.replace(tzinfo=UTC)
            return ended_at
        except ValueError:
            pass
    return event.occurred_at


@router.get("/workouts")
def list_myactivitylog_workouts(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    x_ingest_token: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_db),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    activity_type: str | None = None,
) -> dict[str, Any]:
    """Small MyActivityLog-compatible read endpoint for its connection test."""
    _verify_token(settings, x_api_key, x_ingest_token)
    account = session.scalar(
        select(SourceAccount)
        .where(SourceAccount.source == "apple_health")
        .order_by(SourceAccount.id)
        .limit(1)
    )
    if account is None:
        return {"total": 0, "page": page, "page_size": page_size, "items": []}
    events = session.scalars(
        select(ActivityEvent)
        .where(
            ActivityEvent.account_id == account.id,
            ActivityEvent.kind == "apple_health.workout",
        )
        .order_by(ActivityEvent.occurred_at.desc())
    ).all()
    if activity_type:
        wanted = activity_type.strip().casefold()
        events = [
            event
            for event in events
            if _snake_type(
                str((event.details or {}).get("activity_type") or "")
            ).casefold()
            == wanted
        ]
    total = len(events)
    start = (page - 1) * page_size
    page_events = events[start : start + page_size]
    items: list[dict[str, Any]] = []
    for event in page_events:
        details = event.details or {}
        ended_at = _event_end(event)
        duration_minutes = _number(details.get("duration_minutes"))
        distance_km = _number(details.get("distance_km"))
        items.append(
            {
                "id": str(
                    uuid.uuid5(
                        uuid.NAMESPACE_URL,
                        f"negentropy-log:workout:{event.external_key}",
                    )
                ),
                "hk_uuid": str(details.get("source_uuid") or event.external_key),
                "activity_type": _snake_type(
                    str(details.get("activity_type") or "")
                ),
                "title": event.title,
                "comment": details.get("comment"),
                "start_date": event.occurred_at,
                "end_date": ended_at,
                "duration_sec": (
                    round(duration_minutes * 60, 3)
                    if duration_minutes is not None
                    else round((ended_at - event.occurred_at).total_seconds(), 3)
                ),
                "distance_m": (
                    round(distance_km * 1000, 3)
                    if distance_km is not None
                    else None
                ),
                "energy_kcal": _number(details.get("energy_kcal")),
                "vo2max": None,
                "start_location": None,
                "has_route": False,
                "has_heart_rate": False,
                "is_public": False,
            }
        )
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": items,
    }
