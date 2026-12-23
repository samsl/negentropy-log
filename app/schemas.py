from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class MetricDefinitionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    label: str
    unit: str
    aggregation: Literal["flow", "gauge"]
    source: str
    description: str


class MetricPointOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    metric: str
    local_date: date
    value: float
    unit: str
    details: dict[str, Any]
    updated_at: datetime


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    external_key: str
    occurred_at: datetime
    local_date: date
    title: str | None
    details: dict[str, Any]


class SyncRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    triggered_by: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    counts: dict[str, Any]
    error: str | None


class SourceOut(BaseModel):
    id: int
    source: str
    site: str
    external_id: str
    display_name: str | None
    enabled: bool
    last_success_at: datetime | None
    latest_sync: SyncRunOut | None


class SummaryMetricOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    metric: str
    label: str
    unit: str
    aggregation: str
    value: float
    as_of: date | None = None


class SummaryOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    date_from: date = Field(alias="from")
    date_to: date = Field(alias="to")
    metrics: list[SummaryMetricOut]


class DuolingoMonthOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    month: str
    active_days: int
    total_xp: float
    sessions: int
    learning_minutes: float


class DuolingoYearOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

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
    monthly: list[DuolingoMonthOut]


class AppleHealthWorkoutIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    uuid: str | None = None
    type: str
    start: datetime
    end: datetime
    energy_kcal: float | str | dict[str, Any] | None = None
    distance_m: float | str | dict[str, Any] | None = None
    source_name: str | None = None


class AppleHealthWorkoutOut(BaseModel):
    status: str
    run_id: int
    account_id: int
    event_key: str
    local_date: date
    counts: dict[str, Any]


class MyActivityLogWorkoutIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    source: str = "apple_health"
    activity_type: str
    start_date: datetime
    end_date: datetime
    duration_seconds: float | None = None
    total_distance_meters: float | None = None
    total_energy_kcal: float | None = None
    vo2max: float | None = None
    title: str | None = None
    comment: str | None = None
    heart_rate_samples: list[Any] = Field(default_factory=list)
    route: Any | None = None
    metadata: dict[str, Any] | None = None


class MyActivityLogImportResult(BaseModel):
    status: str
    imported: int
    updated: int
    skipped: int
    failed: int


class HealthOut(BaseModel):
    status: str
