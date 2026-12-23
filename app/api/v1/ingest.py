from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.schemas import AppleHealthWorkoutIn, AppleHealthWorkoutOut
from app.services.apple_health_push import ingest_apple_health_workout

router = APIRouter(prefix="/ingest", tags=["ingest"])


@router.post("/apple-health/workout", response_model=AppleHealthWorkoutOut)
def ingest_apple_health_workout_endpoint(
    payload: AppleHealthWorkoutIn,
    x_ingest_token: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
    session: Session = Depends(get_db),
) -> AppleHealthWorkoutOut:
    expected = (settings.apple_health_ingest_token or "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Apple Health ingest is disabled: APPLE_HEALTH_INGEST_TOKEN is not set",
        )
    if not x_ingest_token or not secrets.compare_digest(x_ingest_token, expected):
        raise HTTPException(status_code=401, detail="Invalid ingest token")

    try:
        result = ingest_apple_health_workout(
            session,
            workout=payload,
            settings=settings,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return AppleHealthWorkoutOut(
        status=result.outcome.status,
        run_id=result.outcome.run_id,
        account_id=result.outcome.account_id,
        event_key=result.event_key,
        local_date=result.local_date,
        counts=result.outcome.counts,
    )
