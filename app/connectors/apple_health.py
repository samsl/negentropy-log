from __future__ import annotations

import hashlib
import math
import zipfile
from collections import defaultdict
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Self
from xml.sax import make_parser
from xml.sax.handler import ContentHandler
from zoneinfo import ZoneInfo

from app.connectors.base import (
    ConnectorError,
    ConnectorPullResult,
    ConnectorSchemaError,
    EventDraft,
    MetricDraft,
    NormalizedDraft,
    RawEnvelope,
)

SOURCE = "apple_health"
SITE = ""
CONNECTOR_VERSION = "apple-health/2"

STEP_RECORD_TYPE = "HKQuantityTypeIdentifierStepCount"
WORKOUT_TAG = "Workout"

ACTIVITY_TYPE_ALIASES = {
    "hiit": "HKWorkoutActivityTypeHighIntensityIntervalTraining",
}

ACTIVITY_LABELS = {
    "HKWorkoutActivityTypeRunning": "跑步",
    "HKWorkoutActivityTypeWalking": "步行",
    "HKWorkoutActivityTypeCycling": "骑行",
    "HKWorkoutActivityTypeSwimming": "游泳",
    "HKWorkoutActivityTypeHiking": "徒步",
    "HKWorkoutActivityTypeYoga": "瑜伽",
    "HKWorkoutActivityTypeFunctionalStrengthTraining": "功能性力量训练",
    "HKWorkoutActivityTypeTraditionalStrengthTraining": "传统力量训练",
    "HKWorkoutActivityTypeHighIntensityIntervalTraining": "高强度间歇训练",
    "HKWorkoutActivityTypeMixedCardio": "混合有氧",
    "HKWorkoutActivityTypeElliptical": "椭圆机",
    "HKWorkoutActivityTypeRowing": "划船",
    "HKWorkoutActivityTypeBadminton": "羽毛球",
    "HKWorkoutActivityTypeBasketball": "篮球",
    "HKWorkoutActivityTypeFootball": "足球",
    "HKWorkoutActivityTypeTennis": "网球",
    "HKWorkoutActivityTypeTableTennis": "乒乓球",
    "HKWorkoutActivityTypeSkiing": "滑雪",
    "HKWorkoutActivityTypeSnowboarding": "单板滑雪",
    "HKWorkoutActivityTypeDance": "舞蹈",
    "HKWorkoutActivityTypeCardioDance": "有氧舞蹈",
    "HKWorkoutActivityTypeCoreTraining": "核心训练",
    "HKWorkoutActivityTypePilates": "普拉提",
    "HKWorkoutActivityTypeMindAndBody": "身心训练",
    "HKWorkoutActivityTypeCrossTraining": "交叉训练",
    "HKWorkoutActivityTypeJumpRope": "跳绳",
    "HKWorkoutActivityTypeOther": "其他",
}


def _parse_float(value: str | None, label: str) -> float:
    if value is None or not str(value).strip():
        raise ConnectorSchemaError(f"Missing numeric value at {label}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ConnectorSchemaError(f"Expected number at {label}, got {value!r}") from exc
    if not math.isfinite(number):
        raise ConnectorSchemaError(f"Expected finite number at {label}, got {value!r}")
    return number


def _parse_apple_datetime(value: str | None, tz: ZoneInfo, label: str) -> datetime:
    if value is None or not value.strip():
        raise ConnectorSchemaError(f"Missing date at {label}")
    text = value.strip()
    parsed: datetime | None = None
    for fmt in (
        "%Y-%m-%d %H:%M:%S %z",
        "%Y-%m-%d %H:%M:%S%z",
        "%Y-%m-%d %H:%M %z",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
    ):
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        break
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as exc:
            raise ConnectorSchemaError(
                f"Unsupported date at {label}: {value!r}"
            ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(UTC)


def _is_iphone_source(source_name: str) -> bool:
    return "iphone" in source_name.casefold()


def _compact_activity(value: str) -> str:
    return "".join(
        character
        for character in value.casefold()
        if character.isalnum()
    )


def normalize_workout_activity_type(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return "HKWorkoutActivityTypeOther"
    if text in ACTIVITY_LABELS:
        return text
    compact = _compact_activity(text)
    alias = ACTIVITY_TYPE_ALIASES.get(compact)
    if alias:
        return alias
    for activity_type, label in ACTIVITY_LABELS.items():
        aliases = {
            activity_type,
            activity_type.removeprefix("HKWorkoutActivityType"),
            label,
        }
        if any(_compact_activity(alias) == compact for alias in aliases):
            return activity_type
    return text


def workout_activity_label(value: str) -> str:
    configured = ACTIVITY_LABELS.get(value)
    if configured:
        return configured
    normalized = normalize_workout_activity_type(value)
    configured = ACTIVITY_LABELS.get(normalized)
    if configured:
        return configured
    return normalized.removeprefix("HKWorkoutActivityType") or "Other"


def workout_external_key(
    activity_type: str,
    started_at: datetime,
    ended_at: datetime,
) -> str:
    """Canonical workout identity across XML imports, Shortcuts and other push clients."""
    seed = "|".join(
        [
            normalize_workout_activity_type(activity_type),
            started_at.astimezone(UTC).isoformat(),
            ended_at.astimezone(UTC).isoformat(),
        ]
    )
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def _activity_label(activity_type: str) -> str:
    return workout_activity_label(activity_type)


def _duration_minutes(
    attributes: dict[str, str],
    started_at: datetime,
    ended_at: datetime,
) -> float:
    raw = attributes.get("duration")
    if raw:
        try:
            value = _parse_float(raw, "Workout.duration")
        except ConnectorSchemaError:
            value = None
        if value is not None:
            unit = (attributes.get("durationUnit") or "").strip().casefold()
            factors = {
                "min": 1.0,
                "mins": 1.0,
                "minute": 1.0,
                "minutes": 1.0,
                "h": 60.0,
                "hr": 60.0,
                "hrs": 60.0,
                "hour": 60.0,
                "hours": 60.0,
                "s": 1.0 / 60.0,
                "sec": 1.0 / 60.0,
                "secs": 1.0 / 60.0,
                "second": 1.0 / 60.0,
                "seconds": 1.0 / 60.0,
            }
            factor = factors.get(unit)
            if factor is not None:
                return round(value * factor, 2)
    return round((ended_at - started_at).total_seconds() / 60, 2)


def _convert_energy_kcal(value: float, unit: str) -> float | None:
    factors = {"kcal": 1.0, "kj": 1.0 / 4.184, "cal": 1.0 / 1000.0}
    factor = factors.get(unit.strip().casefold())
    return round(value * factor, 1) if factor is not None else None


def _energy_kcal(attributes: dict[str, str]) -> float | None:
    raw = attributes.get("totalEnergyBurned")
    if raw is None or not str(raw).strip():
        return None
    return _convert_energy_kcal(
        _parse_float(raw, "Workout.totalEnergyBurned"),
        attributes.get("totalEnergyBurnedUnit") or "",
    )


def _convert_distance_km(value: float, unit: str) -> float | None:
    factors = {
        "km": 1.0,
        "m": 0.001,
        "mi": 1.609344,
        "yd": 0.0009144,
        "ft": 0.0003048,
    }
    factor = factors.get(unit.strip().casefold())
    return round(value * factor, 3) if factor is not None else None


def _distance_km(attributes: dict[str, str]) -> float | None:
    raw = attributes.get("totalDistance")
    if raw is None or not str(raw).strip():
        return None
    return _convert_distance_km(
        _parse_float(raw, "Workout.totalDistance"),
        attributes.get("totalDistanceUnit") or "",
    )


class _AppleHealthHandler(ContentHandler):
    def __init__(self, tz: ZoneInfo) -> None:
        super().__init__()
        self.tz = tz
        self.root_tag: str | None = None
        self.export_date: str | None = None
        self.step_totals: dict[date, dict[str, float]] = defaultdict(
            lambda: defaultdict(float)
        )
        self.step_counts: dict[date, dict[str, int]] = defaultdict(
            lambda: defaultdict(int)
        )
        self.step_records = 0
        self.workouts: list[dict[str, Any]] = []
        self._current_workout: dict[str, Any] | None = None

    def startElement(self, name: str, attrs: Any) -> None:
        if self.root_tag is None:
            self.root_tag = name
        if name == "ExportDate":
            value = attrs.get("value")
            if value:
                self.export_date = value.strip()
        elif name == "Record" and attrs.get("type") == STEP_RECORD_TYPE:
            self._add_step(attrs)
        elif name == WORKOUT_TAG:
            self._start_workout(attrs)
        elif name == "WorkoutStatistics" and self._current_workout is not None:
            self._add_workout_statistics(attrs)

    def endElement(self, name: str) -> None:
        if name == WORKOUT_TAG and self._current_workout is not None:
            self.workouts.append(self._current_workout)
            self._current_workout = None

    def _add_step(self, attrs: Any) -> None:
        value = _parse_float(attrs.get("value"), "Record.value")
        if value <= 0:
            return
        started_at = _parse_apple_datetime(
            attrs.get("startDate"),
            self.tz,
            "Record.startDate",
        )
        local_date = started_at.astimezone(self.tz).date()
        source_name = (attrs.get("sourceName") or "Unknown").strip() or "Unknown"
        self.step_totals[local_date][source_name] += value
        self.step_counts[local_date][source_name] += 1
        self.step_records += 1

    def _start_workout(self, attrs: Any) -> None:
        started_at = _parse_apple_datetime(
            attrs.get("startDate"),
            self.tz,
            "Workout.startDate",
        )
        ended_at = _parse_apple_datetime(
            attrs.get("endDate"),
            self.tz,
            "Workout.endDate",
        )
        activity_type = normalize_workout_activity_type(
            attrs.get("workoutActivityType") or "HKWorkoutActivityTypeOther"
        )
        title = _activity_label(activity_type)
        source_name = (attrs.get("sourceName") or "Unknown").strip() or "Unknown"
        source_uuid = (attrs.get("uuid") or "").strip() or None
        external_key = workout_external_key(
            activity_type,
            started_at,
            ended_at,
        )
        self._current_workout = {
            "external_key": external_key,
            "title": title,
            "started_at": started_at.isoformat(),
            "ended_at": ended_at.isoformat(),
            "activity_type": activity_type,
            "duration_minutes": _duration_minutes(
                attrs,
                started_at,
                ended_at,
            ),
            "energy_kcal": _energy_kcal(attrs),
            "distance_km": _distance_km(attrs),
            "energy_source": (
                "workout_attribute"
                if attrs.get("totalEnergyBurned") is not None
                and str(attrs.get("totalEnergyBurned")).strip()
                else None
            ),
            "distance_source": (
                "workout_attribute"
                if attrs.get("totalDistance") is not None
                and str(attrs.get("totalDistance")).strip()
                else None
            ),
            "source_name": source_name,
            "source_version": attrs.get("sourceVersion"),
            "device": attrs.get("device"),
            "source_uuid": source_uuid,
            "raw_duration": attrs.get("duration"),
            "raw_duration_unit": attrs.get("durationUnit"),
            "raw_energy": attrs.get("totalEnergyBurned"),
            "raw_energy_unit": attrs.get("totalEnergyBurnedUnit"),
            "raw_distance": attrs.get("totalDistance"),
            "raw_distance_unit": attrs.get("totalDistanceUnit"),
        }

    def _add_workout_statistics(self, attrs: Any) -> None:
        if self._current_workout is None:
            return
        statistic_type = attrs.get("type") or ""
        raw_sum = attrs.get("sum")
        if raw_sum is None or not str(raw_sum).strip():
            return
        unit = attrs.get("unit") or ""
        if (
            statistic_type == "HKQuantityTypeIdentifierActiveEnergyBurned"
            and self._current_workout.get("energy_kcal") is None
        ):
            value = _parse_float(raw_sum, "WorkoutStatistics.sum")
            converted = _convert_energy_kcal(value, unit)
            if converted is not None:
                self._current_workout["energy_kcal"] = converted
                self._current_workout["energy_source"] = "workout_statistics"
                self._current_workout["stats_energy"] = raw_sum
                self._current_workout["stats_energy_unit"] = unit
        elif (
            statistic_type.startswith("HKQuantityTypeIdentifierDistance")
            and self._current_workout.get("distance_km") is None
        ):
            value = _parse_float(raw_sum, "WorkoutStatistics.sum")
            converted = _convert_distance_km(value, unit)
            if converted is not None:
                self._current_workout["distance_km"] = converted
                self._current_workout["distance_source"] = "workout_statistics"
                self._current_workout["stats_distance"] = raw_sum
                self._current_workout["stats_distance_unit"] = unit


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _open_export_xml(path: Path) -> Iterator[Any]:
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            members = [
                name
                for name in archive.namelist()
                if name.casefold() == "export.xml"
                or name.casefold().endswith("/export.xml")
            ]
            if not members:
                raise ConnectorError(
                    "Apple Health ZIP does not contain export.xml"
                )
            with archive.open(min(members)) as stream:
                yield stream
    else:
        with path.open("rb") as stream:
            yield stream


def _parse_export(path: Path, tz: ZoneInfo) -> _AppleHealthHandler:
    handler = _AppleHealthHandler(tz)
    parser = make_parser()
    parser.setContentHandler(handler)
    try:
        for stream in _open_export_xml(path):
            parser.parse(stream)
    except ConnectorError:
        raise
    except Exception as exc:
        raise ConnectorError(f"Could not read Apple Health export: {exc}") from exc
    if handler.root_tag != "HealthData":
        raise ConnectorSchemaError(
            f"Expected HealthData root, got {handler.root_tag!r}"
        )
    return handler


def _shard_payload(
    handler: _AppleHealthHandler,
    *,
    month: str,
    source_name: str,
    source_sha256: str,
) -> dict[str, Any]:
    step_sources = []
    for day in sorted(handler.step_totals):
        if day.strftime("%Y-%m") != month:
            continue
        entries = [
            {
                "name": name,
                "value": round(handler.step_totals[day][name], 3),
                "records": handler.step_counts[day][name],
            }
            for name in sorted(handler.step_totals[day])
        ]
        step_sources.append({"date": day.isoformat(), "sources": entries})

    workouts = []
    for workout in handler.workouts:
        started_at = datetime.fromisoformat(workout["started_at"])
        if started_at.astimezone(handler.tz).strftime("%Y-%m") != month:
            continue
        workouts.append(workout)
    workouts.sort(key=lambda item: (item["started_at"], item["external_key"]))

    return {
        "operation": "apple_health_export",
        "shard": month,
        "source_file": {
            "name": source_name,
            "sha256": source_sha256,
            "export_date": handler.export_date,
        },
        "step_sources": step_sources,
        "workouts": workouts,
    }


def _normalize_steps(
    payload: dict[str, Any],
) -> list[MetricDraft]:
    raw_steps = payload.get("step_sources")
    if raw_steps is None:
        return []
    if not isinstance(raw_steps, list):
        raise ConnectorSchemaError("apple_health.step_sources must be a list")

    drafts: list[MetricDraft] = []
    for item in raw_steps:
        if not isinstance(item, dict):
            raise ConnectorSchemaError("apple_health step day must be an object")
        day_raw = item.get("date")
        if not isinstance(day_raw, str):
            raise ConnectorSchemaError("apple_health step day date is missing")
        try:
            local_date = date.fromisoformat(day_raw)
        except ValueError as exc:
            raise ConnectorSchemaError(
                f"Invalid apple_health step date: {day_raw!r}"
            ) from exc

        source_items = item.get("sources")
        if not isinstance(source_items, list) or not source_items:
            raise ConnectorSchemaError(
                f"apple_health step sources are missing for {day_raw}"
            )
        by_source: dict[str, dict[str, Any]] = {}
        for source in source_items:
            if not isinstance(source, dict):
                raise ConnectorSchemaError("apple_health step source must be an object")
            name = source.get("name")
            if not isinstance(name, str) or not name:
                raise ConnectorSchemaError("apple_health step source name is missing")
            value = _parse_float(str(source.get("value")), "step value")
            records = source.get("records")
            if not isinstance(records, int) or isinstance(records, bool):
                raise ConnectorSchemaError(
                    f"apple_health step record count is invalid for {name}"
                )
            current = by_source.get(name)
            if current is None:
                by_source[name] = {"value": value, "records": records}
            else:
                current["value"] += value
                current["records"] += records

        iphone_sources = [
            name for name in by_source if _is_iphone_source(name)
        ]
        if iphone_sources:
            selected_sources = iphone_sources
            fallback = False
            policy = "iphone"
        else:
            selected_sources = [
                min(
                    by_source,
                    key=lambda name: (-by_source[name]["value"], name),
                )
            ]
            fallback = True
            policy = "other_source"

        selected_value = sum(
            by_source[name]["value"] for name in selected_sources
        )
        drafts.append(
            MetricDraft(
                metric="apple_health.steps_daily",
                local_date=local_date,
                value=round(selected_value, 3),
                details={
                    "source_policy": "iphone_primary",
                    "selection": policy,
                    "fallback": fallback,
                    "selected_sources": sorted(selected_sources),
                    "selected_value": round(selected_value, 3),
                    "record_count": sum(
                        by_source[name]["records"] for name in selected_sources
                    ),
                    "by_source": {
                        name: {
                            "value": round(by_source[name]["value"], 3),
                            "records": by_source[name]["records"],
                        }
                        for name in sorted(by_source)
                    },
                },
            )
        )
    return drafts


def _normalize_workouts(
    payload: dict[str, Any],
    *,
    tz: ZoneInfo,
) -> list[EventDraft]:
    raw_workouts = payload.get("workouts")
    if raw_workouts is None:
        return []
    if not isinstance(raw_workouts, list):
        raise ConnectorSchemaError("apple_health.workouts must be a list")

    drafts: list[EventDraft] = []
    for item in raw_workouts:
        if not isinstance(item, dict):
            raise ConnectorSchemaError("apple_health workout must be an object")
        raw_external_key = item.get("external_key")
        if not isinstance(raw_external_key, str) or not raw_external_key:
            raise ConnectorSchemaError("apple_health workout external_key is missing")
        activity_type = str(
            item.get("activity_type") or "HKWorkoutActivityTypeOther"
        )
        title = item.get("title")
        if not isinstance(title, str) or not title:
            title = _activity_label(activity_type)
        started_raw = item.get("started_at")
        if not isinstance(started_raw, str):
            raise ConnectorSchemaError("apple_health workout started_at is missing")
        started_at = _parse_apple_datetime(started_raw, tz, "workout started_at")
        ended_raw = item.get("ended_at")
        override = item.get("external_key_override")
        if isinstance(override, str) and override:
            external_key = override
        elif isinstance(ended_raw, str):
            ended_at = _parse_apple_datetime(ended_raw, tz, "workout ended_at")
            external_key = workout_external_key(
                activity_type,
                started_at,
                ended_at,
            )
        else:
            external_key = raw_external_key
        details = {
            key: value
            for key, value in item.items()
            if key
            not in {
                "external_key",
                "external_key_override",
                "title",
                "started_at",
            }
        }
        drafts.append(
            EventDraft(
                kind="apple_health.workout",
                external_key=external_key,
                occurred_at=started_at,
                local_date=started_at.astimezone(tz).date(),
                title=title,
                details=details,
            )
        )
    return drafts


def normalize_apple_health(
    payload: dict[str, Any],
    *,
    fetched_at: datetime,
    tz: ZoneInfo,
) -> list[NormalizedDraft]:
    del fetched_at
    operation = payload.get("operation")
    if operation == "apple_health_workout_push":
        return _normalize_workouts(payload, tz=tz)
    if operation != "apple_health_export":
        raise ConnectorSchemaError(
            f"Unknown Apple Health operation: {operation!r}"
        )
    return [*_normalize_steps(payload), *_normalize_workouts(payload, tz=tz)]


class AppleHealthConnector:
    source = SOURCE
    site = SITE
    connector_version = CONNECTOR_VERSION

    def __init__(
        self,
        path: str | Path,
        *,
        timezone: str = "Asia/Shanghai",
        source_sha256: str | None = None,
        archive_path: str | Path | None = None,
    ) -> None:
        self.path = Path(path).expanduser()
        if not self.path.is_file():
            raise ConnectorError(f"Apple Health export not found: {self.path}")
        self.tz = ZoneInfo(timezone)
        self._source_sha256 = source_sha256
        self._archive_path = str(archive_path) if archive_path else None

    def pull(
        self,
        *,
        all_years: bool = False,
        fetched_at: datetime | None = None,
    ) -> ConnectorPullResult:
        del all_years
        at = fetched_at or datetime.now(UTC)
        if at.tzinfo is None:
            raise ValueError("fetched_at must be timezone-aware")
        sha256 = self._source_sha256 or _sha256_file(self.path)
        handler = _parse_export(self.path, self.tz)
        if not handler.step_totals and not handler.workouts:
            raise ConnectorError(
                "No supported Apple Health records found (steps / workouts)"
            )

        months = {day.strftime("%Y-%m") for day in handler.step_totals}
        months.update(
            datetime.fromisoformat(workout["started_at"])
            .astimezone(handler.tz)
            .strftime("%Y-%m")
            for workout in handler.workouts
        )
        key_version = self.connector_version.replace("/", "-")
        envelopes = [
            RawEnvelope(
                external_key=f"apple_health:{key_version}:{sha256[:16]}:{month}",
                fetched_at=at,
                payload=_shard_payload(
                    handler,
                    month=month,
                    source_name=self.path.name,
                    source_sha256=sha256,
                ),
                connector_version=self.connector_version,
            )
            for month in sorted(months)
        ]
        meta: dict[str, Any] = {
            "source_file": self.path.name,
            "source_sha256": sha256,
            "export_date": handler.export_date,
            "months": len(envelopes),
            "step_records": handler.step_records,
            "workouts": len(handler.workouts),
        }
        if self._archive_path:
            meta["archive_path"] = self._archive_path
        return ConnectorPullResult(envelopes=envelopes, meta=meta)

    def close(self) -> None:
        return None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
