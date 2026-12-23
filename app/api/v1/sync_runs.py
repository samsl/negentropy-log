from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import SourceAccount, SyncRun
from app.schemas import SyncRunOut

router = APIRouter(prefix="/sync-runs", tags=["sources"])


@router.get("", response_model=list[SyncRunOut])
def list_sync_runs(
    limit: int = Query(default=20, ge=1, le=100),
    source: str | None = None,
    session: Session = Depends(get_db),
) -> list[SyncRun]:
    statement = select(SyncRun).order_by(
        SyncRun.started_at.desc(), SyncRun.id.desc()
    ).limit(limit)
    if source:
        statement = statement.join(
            SourceAccount, SourceAccount.id == SyncRun.account_id
        ).where(SourceAccount.source == source)
    return list(session.scalars(statement))
