from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.connectors import APPLE_HEALTH_SOURCE
from app.connectors.apple_health import (
    normalize_workout_activity_type,
    workout_activity_label,
    workout_external_key,
)
from app.connectors.base import (
    ConnectorPullResult,
    RawEnvelope,
)
from app.models import ActivityEvent, SourceAccount
from app.schemas import AppleHealthWorkoutIn
from app.services.sync import (
    SyncOutcome,
    _maybe_export_obsidian_dashboard,
    sync_connector,
)

_NUMBER = re.compile(r"[-+]?\d+(?:\.\d+)?")
_MATCH_TOLERANCE = timedelta(seconds=5)


@dataclass(frozen=True)
class AppleHealthWorkoutPushResult:
    outcome: SyncOutcome
    event_key: str
    local_date: date


@dataclass(frozen=True)
class AppleHealthWorkoutBatchResult:
    outcome: SyncOutcome
    event_keys: list[str]
    local_dates: list[date]


class _AppleHealthPushConnector:
    source = APPLE_HEALTH_SOURCE
    site = ""
    connector_version = "apple-health/1"

    def __init__(self, envelope: RawEnvelope) -> None:
        self.envelope = envelope

    def pull(
        self,
        *,
        all_years: bool = False,
        fetched_at: datetime | None = None,
    ) -> ConnectorPullResult:
        del all_years, fetched_at
        return ConnectorPullResult(envelopes=[self.envelope], meta={})

    def close(self) -> None:
        return None


def _parse_measurement(
    value: Any,
    *,
    label: str,
    unit_factors: dict[str, float],
    default_factor: float,
) -> float | None:
    if value is None:
        return None
    if isinstance(value, dict):
        raw_value = value.get("value", value.get("sum"))
        raw_unit = value.get("unit") or ""
    else:
        raw_value = value
        raw_unit = ""
    if raw_value is None or isinstance(raw_value, bool):
        return None
    if isinstance(raw_value, (int, float)):
        number = float(raw_value)
    else:
        text = str(raw_value).strip()
        if not text:
            return None
        match = _NUMBER.search(text)
        if match is None:
            raise ValueError(f"{label} is not numeric")
        number = float(match.group(0))
        if not raw_unit:
            suffix = text[match.end() :].strip()
            raw_unit = suffix
    unit = str(raw_unit or "").strip().casefold()
    factor = unit_factors.get(unit, default_factor)
    return round(number * factor, 3)


def _parse_energy_kcal(value: Any) -> float | None:
    return _parse_measurement(
        value,
        label="energy_kcal",
        unit_factors={
            "kcal": 1.0,
            "kilocalories": 1.0,
            "kj": 1.0 / 4.184,
            "cal": 1.0 / 1000.0,
        },
        default_factor=1.0,
    )


def _parse_distance_km(value: Any) -> float | None:
    return _parse_measurement(
        value,
        label="distance_m",
        unit_factors={
            "m": 0.001,
            "meter": 0.001,
            "meters": 0.001,
            "km": 1.0,
            "mi": 1.609344,
            "ft": 0.0003048,
        },
        default_factor=0.001,
    )


def _timestamp(value: datetime, tz) -> datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=tz)
    return value.astimezone(UTC)


def _workout_record(
    workout: AppleHealthWorkoutIn,
    *,
    tz,
) -> tuple[dict[str, Any], date]:
    activity_type = normalize_workout_activity_type(workout.type)
    started_at = _timestamp(workout.start, tz)
    ended_at = _timestamp(workout.end, tz)
    if ended_at <= started_at:
        raise ValueError("workout end must be after start")
    uuid = (workout.uuid or "").strip() or None
    external_key = workout_external_key(
        activity_type,
        started_at,
        ended_at,
    )
    duration_minutes = round(
        (ended_at - started_at).total_seconds() / 60,
        2,
    )
    energy_kcal = _parse_energy_kcal(workout.energy_kcal)
    distance_km = _parse_distance_km(workout.distance_m)
    source_name = (workout.source_name or "iOS Shortcut").strip() or "iOS Shortcut"
    record = {
        "external_key": external_key,
        "title": workout_activity_label(activity_type),
        "started_at": started_at.isoformat(),
        "ended_at": ended_at.isoformat(),
        "activity_type": activity_type,
        "duration_minutes": duration_minutes,
        "energy_kcal": energy_kcal,
        "distance_km": distance_km,
        "source_name": source_name,
        "source_version": None,
        "device": None,
        "source_uuid": uuid,
        "raw_duration": None,
        "raw_duration_unit": None,
        "raw_energy": None,
        "raw_energy_unit": None,
        "raw_distance": None,
        "raw_distance_unit": None,
        "energy_source": "push" if energy_kcal is not None else None,
        "distance_source": "push" if distance_km is not None else None,
    }
    return record, started_at.astimezone(tz).date()


def _event_end(event: ActivityEvent) -> datetime | None:
    details = event.details or {}
    ended_raw = details.get("ended_at")
    if not isinstance(ended_raw, str):
        return None
    try:
        ended_at = datetime.fromisoformat(ended_raw)
    except ValueError:
        return None
    if ended_at.tzinfo is None:
        ended_at = ended_at.replace(tzinfo=UTC)
    return ended_at


def _match_existing_keys(
    session: Session,
    records: list[dict[str, Any]],
) -> None:
    """Reuse an existing event key when HealthKit timestamps differ by a second or two."""
    account = session.scalar(
        select(SourceAccount)
        .where(SourceAccount.source == APPLE_HEALTH_SOURCE)
        .order_by(SourceAccount.id)
        .limit(1)
    )
    if account is None:
        return
    existing = session.scalars(
        select(ActivityEvent).where(
            ActivityEvent.account_id == account.id,
            ActivityEvent.kind == "apple_health.workout",
        )
    ).all()
    by_type: dict[str, list[ActivityEvent]] = defaultdict(list)
    by_uuid: dict[str, ActivityEvent] = {}
    for event in existing:
        details = event.details or {}
        by_type[
            normalize_workout_activity_type(
                str(details.get("activity_type") or "")
            )
        ].append(event)
        source_uuid = details.get("source_uuid")
        if isinstance(source_uuid, str) and source_uuid:
            by_uuid.setdefault(source_uuid, event)

    for record in records:
        source_uuid = record.get("source_uuid")
        if isinstance(source_uuid, str) and source_uuid in by_uuid:
            matched_key = by_uuid[source_uuid].external_key
            if matched_key != record["external_key"]:
                record["external_key_override"] = matched_key
            continue
        activity_type = str(record["activity_type"])
        started_at = datetime.fromisoformat(str(record["started_at"]))
        ended_at = datetime.fromisoformat(str(record["ended_at"]))
        candidates = by_type.get(activity_type, [])
        best: ActivityEvent | None = None
        best_delta = _MATCH_TOLERANCE.total_seconds() + 1
        for candidate in candidates:
            candidate_end = _event_end(candidate)
            if candidate_end is None:
                continue
            candidate_start = candidate.occurred_at
            if candidate_start.tzinfo is None:
                candidate_start = candidate_start.replace(tzinfo=UTC)
            start_delta = abs((candidate_start - started_at).total_seconds())
            end_delta = abs((candidate_end - ended_at).total_seconds())
            if start_delta > _MATCH_TOLERANCE.total_seconds():
                continue
            if end_delta > _MATCH_TOLERANCE.total_seconds():
                continue
            total_delta = start_delta + end_delta
            if total_delta < best_delta:
                best = candidate
                best_delta = total_delta
        if best is not None and best.external_key != record["external_key"]:
            record["external_key_override"] = best.external_key


def ingest_apple_health_workouts(
    session: Session,
    *,
    workouts: list[AppleHealthWorkoutIn],
    settings: Settings,
    triggered_by: str = "shortcut",
) -> AppleHealthWorkoutBatchResult:
    if not workouts:
        raise ValueError("at least one workout is required")
    records: list[dict[str, Any]] = []
    local_dates: list[date] = []
    for workout in workouts:
        record, local_date = _workout_record(workout, tz=settings.tzinfo)
        records.append(record)
        local_dates.append(local_date)
    _match_existing_keys(session, records)
    payload = {
        "operation": "apple_health_workout_push",
        "workouts": records,
    }
    digest = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    envelope = RawEnvelope(
        external_key=f"apple_health_push:{digest[:16]}",
        fetched_at=datetime.now(UTC),
        payload=payload,
        connector_version="apple-health/1",
    )
    outcome = sync_connector(
        session,
        connector=_AppleHealthPushConnector(envelope),
        external_id="local",
        display_name="Apple Health",
        triggered_by=triggered_by,
        timezone_name=settings.timezone,
    )
    _maybe_export_obsidian_dashboard(session, settings)
    return AppleHealthWorkoutBatchResult(
        outcome=outcome,
        event_keys=[str(record["external_key"]) for record in records],
        local_dates=local_dates,
    )


def ingest_apple_health_workout(
    session: Session,
    *,
    workout: AppleHealthWorkoutIn,
    settings: Settings,
) -> AppleHealthWorkoutPushResult:
    result = ingest_apple_health_workouts(
        session,
        workouts=[workout],
        settings=settings,
        triggered_by="shortcut",
    )
    return AppleHealthWorkoutPushResult(
        outcome=result.outcome,
        event_key=result.event_keys[0],
        local_date=result.local_dates[0],
    )
