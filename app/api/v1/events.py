from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.schemas import EventOut
from app.services.stats import fetch_events, resolve_date_range

router = APIRouter(prefix="/events", tags=["events"])


@router.get("", response_model=list[EventOut])
def list_events(
    kind: str | None = None,
    source: str | None = None,
    date_from: date | None = Query(default=None, alias="from"),
    date_to: date | None = Query(default=None, alias="to"),
    limit: int = Query(default=100, ge=1, le=500),
    session: Session = Depends(get_db),
) -> list[EventOut]:
    try:
        start, end = resolve_date_range(
            date_from=date_from,
            date_to=date_to,
            tz=get_settings().tzinfo,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    events = fetch_events(
        session,
        kind=kind,
        date_from=start,
        date_to=end,
        source=source,
        limit=limit,
    )
    return list(events)
