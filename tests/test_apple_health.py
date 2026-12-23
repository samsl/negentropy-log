from __future__ import annotations

import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.connectors import (
    APPLE_HEALTH_SOURCE,
    AppleHealthConnector,
    normalize_apple_health,
)
from app.connectors.apple_health import workout_external_key
from app.connectors.base import ConnectorError, EventDraft, MetricDraft
from app.models import ActivityEvent, MetricPoint, RawRecord, SourceAccount, SyncRun
from app.services.apple_health_import import import_apple_health
from tests.helpers import TZ

FIXTURE = Path(__file__).parent / "fixtures" / "apple_health_export.xml"
FETCHED_AT = datetime(2026, 12, 21, 6, 0, tzinfo=UTC)


def _normalized(result) -> list:
    drafts = []
    for envelope in result.envelopes:
        drafts.extend(
            normalize_apple_health(
                envelope.payload,
                fetched_at=envelope.fetched_at,
                tz=TZ,
            )
        )
    return drafts


def test_connector_parses_steps_workouts_and_shards_by_month() -> None:
    with AppleHealthConnector(
        FIXTURE,
        timezone="Asia/Shanghai",
    ) as connector:
        result = connector.pull(fetched_at=FETCHED_AT)

    assert result.meta["months"] == 2
    assert result.meta["step_records"] == 9
    assert result.meta["workouts"] == 3
    assert result.meta["export_date"] == "2026-12-21 14:00:00 +0800"
    assert [envelope.payload["shard"] for envelope in result.envelopes] == [
        "2026-11",
        "2026-12",
    ]
    assert all(
        envelope.connector_version == "apple-health/2"
        for envelope in result.envelopes
    )

    drafts = _normalized(result)
    metrics = {
        draft.local_date: draft
        for draft in drafts
        if isinstance(draft, MetricDraft)
    }
    assert {
        day.isoformat(): draft.value
        for day, draft in sorted(metrics.items())
    } == {
        "2026-11-30": 120.0,
        "2026-12-17": 250.0,
        "2026-12-18": 300.0,
        "2026-12-19": 150.0,
    }
    assert metrics[datetime(2026, 12, 19, tzinfo=TZ).date()].details["selection"] == "iphone"
    assert metrics[datetime(2026, 12, 19, tzinfo=TZ).date()].details["fallback"] is False
    assert metrics[datetime(2026, 12, 19, tzinfo=TZ).date()].details["selected_sources"] == [
        "Test iPhone"
    ]
    assert metrics[datetime(2026, 12, 18, tzinfo=TZ).date()].details["fallback"] is True
    assert metrics[datetime(2026, 12, 18, tzinfo=TZ).date()].details["selected_sources"] == [
        "Test Apple Watch"
    ]
    assert metrics[datetime(2026, 12, 17, tzinfo=TZ).date()].details["selected_sources"] == [
        "StepsApp"
    ]

    events = [draft for draft in drafts if isinstance(draft, EventDraft)]
    assert {event.title for event in events} == {"跑步", "步行", "徒步"}
    running = next(event for event in events if event.title == "跑步")
    assert running.kind == "apple_health.workout"
    assert running.external_key == workout_external_key(
        "HKWorkoutActivityTypeRunning",
        datetime(2026, 12, 19, 10, 0, tzinfo=UTC),
        datetime(2026, 12, 19, 10, 30, tzinfo=UTC),
    )
    assert running.details["source_uuid"] == "RUN-UUID-1"
    assert running.occurred_at == datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
    assert running.details["duration_minutes"] == 30.0
    assert running.details["energy_kcal"] == 300.0
    assert running.details["distance_km"] == 5.0
    walking = next(event for event in events if event.title == "步行")
    assert len(walking.external_key) == 64
    assert walking.details["energy_kcal"] == 100.0
    assert walking.details["distance_km"] == 3.2
    assert walking.details["energy_source"] == "workout_statistics"


def test_import_archives_export_and_is_idempotent(session_factory, tmp_path) -> None:
    zip_path = tmp_path / "export.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(FIXTURE, "apple_health_export/export.xml")
    archive_dir = tmp_path / "archive"

    with session_factory() as session:
        first = import_apple_health(
            session,
            path=zip_path,
            archive_dir=archive_dir,
            fetched_at=FETCHED_AT,
        )

    assert first.status == "success"
    assert first.counts["envelopes"] == 2
    assert first.counts["raw_new"] == 2
    assert first.counts["metrics_upserted"] == 4
    assert first.counts["events_upserted"] == 3
    assert first.counts["workouts"] == 3
    archive_path = Path(first.counts["archive_path"])
    assert archive_path.is_file()
    assert archive_path.parent == archive_dir.resolve()
    assert archive_path.read_bytes() == zip_path.read_bytes()

    with session_factory() as session:
        account = session.scalar(select(SourceAccount))
        assert account.source == APPLE_HEALTH_SOURCE
        assert account.site == ""
        assert account.external_id == "local"
        assert account.display_name == "Apple Health"
        assert session.scalar(select(func.count()).select_from(RawRecord)) == 2
        assert session.scalar(select(func.count()).select_from(MetricPoint)) == 4
        assert session.scalar(select(func.count()).select_from(ActivityEvent)) == 3
        run = session.scalar(select(SyncRun))
        assert run.status == "success"
        assert run.triggered_by == "import"
        points = session.scalars(
            select(MetricPoint).order_by(MetricPoint.local_date)
        ).all()
        assert [(point.local_date.isoformat(), point.value) for point in points] == [
            ("2026-11-30", 120.0),
            ("2026-12-17", 250.0),
            ("2026-12-18", 300.0),
            ("2026-12-19", 150.0),
        ]
        assert points[0].metric == "apple_health.steps_daily"
        assert points[0].unit == "steps"
        assert points[-1].details["fallback"] is False

    with session_factory() as session:
        second = import_apple_health(
            session,
            path=zip_path,
            archive_dir=archive_dir,
            fetched_at=FETCHED_AT,
        )

    assert second.counts["raw_new"] == 0
    assert second.counts["metrics_upserted"] == 4
    assert second.counts["events_upserted"] == 3
    assert Path(second.counts["archive_path"]) == archive_path
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(RawRecord)) == 2
        assert session.scalar(select(func.count()).select_from(MetricPoint)) == 4
        assert session.scalar(select(func.count()).select_from(ActivityEvent)) == 3


def test_zip_without_export_xml_is_rejected(tmp_path) -> None:
    zip_path = tmp_path / "export.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr("apple_health_export/export_cda.xml", "<foo/>")

    with AppleHealthConnector(zip_path) as connector, pytest.raises(
        ConnectorError, match="export.xml"
    ):
        connector.pull(fetched_at=FETCHED_AT)


def test_export_without_supported_records_is_rejected(tmp_path) -> None:
    xml_path = tmp_path / "export.xml"
    xml_path.write_text(
        '<HealthData><ExportDate value="2026-12-21 14:00:00 +0800"/></HealthData>',
        encoding="utf-8",
    )

    with AppleHealthConnector(xml_path) as connector, pytest.raises(
        ConnectorError, match="No supported Apple Health records"
    ):
        connector.pull(fetched_at=FETCHED_AT)
