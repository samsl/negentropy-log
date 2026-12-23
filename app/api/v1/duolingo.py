from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.schemas import DuolingoYearOut
from app.services.duolingo_report import build_duolingo_year_summary

router = APIRouter(prefix="/duolingo", tags=["duolingo"])


@router.get("/yearly", response_model=DuolingoYearOut)
def yearly_summary(
    year: int | None = Query(default=None, ge=2000, le=2100),
    session: Session = Depends(get_db),
) -> DuolingoYearOut:
    if year is None:
        year = datetime.now(get_settings().tzinfo).year
    summary = build_duolingo_year_summary(session, year=year)
    return DuolingoYearOut.model_validate(summary)
