from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.base import ConnectorError, ConnectorUserNotFound
from app.db import get_db
from app.models import SourceAccount, SyncRun
from app.schemas import SourceOut, SyncRunOut
from app.services.sync import (
    SyncConfigError,
    SyncOptionError,
    UnsupportedSourceError,
    sync_source,
)

router = APIRouter(prefix="/sources", tags=["sources"])


def _last_success_at(account: SourceAccount) -> datetime | None:
    if not isinstance(account.state, dict):
        return None
    raw = account.state.get("last_success_at")
    if not isinstance(raw, str):
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


@router.get("", response_model=list[SourceOut])
def list_sources(session: Session = Depends(get_db)) -> list[SourceOut]:
    accounts = session.scalars(
        select(SourceAccount).order_by(SourceAccount.id)
    ).all()
    items: list[SourceOut] = []
    for account in accounts:
        latest = session.scalar(
            select(SyncRun)
            .where(SyncRun.account_id == account.id)
            .order_by(SyncRun.started_at.desc(), SyncRun.id.desc())
            .limit(1)
        )
        items.append(
            SourceOut(
                id=account.id,
                source=account.source,
                site=account.site,
                external_id=account.external_id,
                display_name=account.display_name,
                enabled=account.enabled,
                last_success_at=_last_success_at(account),
                latest_sync=(
                    SyncRunOut.model_validate(latest) if latest is not None else None
                ),
            )
        )
    return items


@router.post("/{source}/sync", response_model=SyncRunOut)
def trigger_sync(
    source: str,
    all_years: bool = False,
    session: Session = Depends(get_db),
) -> SyncRunOut:
    try:
        outcome = sync_source(
            session,
            source=source,
            all_years=all_years,
            triggered_by="api",
        )
    except UnsupportedSourceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SyncOptionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SyncConfigError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ConnectorUserNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConnectorError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    run = session.get(SyncRun, outcome.run_id)
    if run is None:
        raise HTTPException(status_code=500, detail="sync run was not persisted")
    return SyncRunOut.model_validate(run)
