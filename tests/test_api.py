from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.v1 import sources as sources_api
from app.config import Settings, get_settings
from app.connectors import DUOLINGO_SITE, DUOLINGO_SOURCE
from app.connectors.apple_health import workout_external_key
from app.db import get_db
from app.main import app
from app.models import ActivityEvent, SyncRun
from app.services.sync import SyncOutcome, sync_duolingo, sync_leetcode_cn
from tests.helpers import (
    FETCHED_AT,
    FakeConnector,
    duolingo_envelope,
    load_data,
    make_envelope,
    sample_envelopes,
)


@pytest.fixture
def client(session_factory):
    def override_get_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def seeded_client(session_factory, client):
    with session_factory() as session:
        sync_leetcode_cn(
            session,
            username="alice",
            connector=FakeConnector(sample_envelopes(), active_years=[2026]),
            fetched_at=FETCHED_AT,
        )
    return client


def test_health_and_meta(client) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}

    meta = client.get("/api/v1/meta/metrics")
    assert meta.status_code == 200
    names = {item["name"] for item in meta.json()}
    assert names == {
        "leetcode.daily_submissions",
        "leetcode.solved_total",
        "leetcode.accepted_submissions_total",
        "leetcode.total_submissions_total",
        "leetcode.current_streak",
        "duolingo.total_xp",
        "duolingo.current_streak",
        "duolingo.xp_daily",
        "apple_health.steps_daily",
        "dsh.tokens_daily",
        "psn.games_played",
        "psn.playtime_minutes",
        "psn.trophies_total",
    }


def test_sources_and_sync_runs(seeded_client) -> None:
    sources = seeded_client.get("/api/v1/sources")
    assert sources.status_code == 200
    payload = sources.json()
    assert len(payload) == 1
    assert payload[0]["source"] == "leetcode"
    assert payload[0]["site"] == "cn"
    assert payload[0]["external_id"] == "alice"
    assert payload[0]["latest_sync"]["status"] == "success"
    assert payload[0]["last_success_at"] is not None

    runs = seeded_client.get("/api/v1/sync-runs")
    assert runs.status_code == 200
    assert runs.json()[0]["triggered_by"] == "cli"

    assert seeded_client.get("/api/v1/sync-runs?source=duolingo").json() == []


def test_metrics_query_and_validation(seeded_client) -> None:
    response = seeded_client.get(
        "/api/v1/metrics",
        params={
            "metric": "leetcode.daily_submissions",
            "from": "2026-12-17",
            "to": "2026-12-18",
        },
    )
    assert response.status_code == 200
    points = response.json()
    assert [(point["local_date"], point["value"]) for point in points] == [
        ("2026-12-17", 3.0),
        ("2026-12-18", 2.0),
    ]
    assert points[0]["unit"] == "submissions"

    all_points = seeded_client.get(
        "/api/v1/metrics",
        params={"from": "2026-12-17", "to": "2026-12-19"},
    )
    assert all_points.status_code == 200
    assert len(all_points.json()) == 6

    unknown = seeded_client.get(
        "/api/v1/metrics",
        params={"metric": "leetcode.unknown"},
    )
    assert unknown.status_code == 400

    bad_range = seeded_client.get(
        "/api/v1/metrics",
        params={"from": "2026-12-20", "to": "2026-12-19"},
    )
    assert bad_range.status_code == 400


def test_summary_flow_gauge_and_date_aliases(seeded_client) -> None:
    response = seeded_client.get(
        "/api/v1/summary",
        params={"from": "2026-12-17", "to": "2026-12-19"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["from"] == "2026-12-17"
    assert payload["to"] == "2026-12-19"

    metrics = {item["metric"]: item for item in payload["metrics"]}
    assert metrics["leetcode.daily_submissions"]["aggregation"] == "flow"
    assert metrics["leetcode.daily_submissions"]["value"] == 5.0
    assert metrics["leetcode.daily_submissions"]["as_of"] is None
    assert metrics["leetcode.solved_total"]["aggregation"] == "gauge"
    assert metrics["leetcode.solved_total"]["value"] == 7.0
    assert metrics["leetcode.solved_total"]["as_of"] == "2026-12-19"
    assert metrics["leetcode.current_streak"]["value"] == 2.0

    filtered = seeded_client.get(
        "/api/v1/summary",
        params={
            "from": "2026-12-17",
            "to": "2026-12-19",
            "metric": "leetcode.daily_submissions",
        },
    )
    assert [item["metric"] for item in filtered.json()["metrics"]] == [
        "leetcode.daily_submissions"
    ]


def test_events(seeded_client) -> None:
    response = seeded_client.get(
        "/api/v1/events",
        params={
            "from": "2026-12-17",
            "to": "2026-12-18",
            "kind": "leetcode.accepted_submission",
        },
    )
    assert response.status_code == 200
    events = response.json()
    assert len(events) == 2
    assert events[0]["title"] == "两数之和"
    assert events[0]["local_date"] == "2026-12-18"
    assert events[0]["details"]["question_frontend_id"] == "1"


def test_sync_endpoint_guards(seeded_client) -> None:
    unsupported = seeded_client.post("/api/v1/sources/douyin/sync")
    assert unsupported.status_code == 404

    missing_config = seeded_client.post("/api/v1/sources/duolingo/sync")
    assert missing_config.status_code == 409


def test_sync_endpoint_option_guard(seeded_client) -> None:
    option_error = seeded_client.post(
        "/api/v1/sources/duolingo/sync",
        params={"all_years": "true"},
    )
    assert option_error.status_code == 400


def test_sync_endpoint_success_path(
    seeded_client, session_factory, monkeypatch
) -> None:
    with session_factory() as session:
        run = session.scalar(select(SyncRun))
        assert run is not None
        run_id = run.id
        account_id = run.account_id

    monkeypatch.setattr(
        sources_api,
        "sync_source",
        lambda *args, **kwargs: SyncOutcome(
            run_id=run_id,
            account_id=account_id,
            status="success",
            counts={"envelopes": 0},
        ),
    )

    response = seeded_client.post("/api/v1/sources/leetcode/sync")
    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == run_id
    assert payload["status"] == "success"


def test_duolingo_source_and_metrics(client, session_factory) -> None:
    with session_factory() as session:
        sync_duolingo(
            session,
            username="alice",
            connector=FakeConnector(
                [duolingo_envelope(total_xp=100, streak=2, fetched_at=FETCHED_AT)],
                source=DUOLINGO_SOURCE,
                site=DUOLINGO_SITE,
            ),
            fetched_at=FETCHED_AT,
        )

    sources = client.get("/api/v1/sources")
    assert sources.status_code == 200
    assert [(item["source"], item["site"]) for item in sources.json()] == [
        ("duolingo", "")
    ]

    metrics = client.get(
        "/api/v1/metrics",
        params={
            "metric": "duolingo.total_xp",
            "from": "2026-12-19",
            "to": "2026-12-19",
        },
    )
    assert metrics.status_code == 200
    payload = metrics.json()
    assert len(payload) == 1
    assert payload[0]["value"] == 100.0
    assert payload[0]["unit"] == "XP"


def test_duolingo_yearly_report_endpoint(client, session_factory) -> None:
    with session_factory() as session:
        sync_duolingo(
            session,
            username="alice",
            connector=FakeConnector(
                [
                    duolingo_envelope(
                        total_xp=1234,
                        streak=5,
                        fetched_at=FETCHED_AT,
                    ),
                    make_envelope(
                        "xp_summaries",
                        load_data("duolingo_xp_summaries.json"),
                        suffix="xp",
                    ),
                ],
                source=DUOLINGO_SOURCE,
                site=DUOLINGO_SITE,
            ),
            fetched_at=FETCHED_AT,
        )

    response = client.get(
        "/api/v1/duolingo/yearly",
        params={"year": 2026},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["year"] == 2026
    assert payload["active_days"] == 3
    assert payload["total_xp"] == 1832.0
    assert payload["sessions"] == 15
    assert payload["learning_minutes"] == 38.3
    assert payload["current_streak"] == 5.0
    assert payload["longest_streak_in_year"] == 3
    assert payload["monthly"][0]["month"] == "2026-12"


def test_apple_health_workout_ingest_requires_token_and_is_idempotent(
    client,
    session_factory,
) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(
        apple_health_ingest_token="test-ingest-token",
        obsidian_dashboard_path="",
    )
    payload = {
        "uuid": "shortcut-run-1",
        "type": "Running",
        "start": "2026-12-21T19:00:00+08:00",
        "end": "2026-12-21T19:30:00+08:00",
        "energy_kcal": "260.9 kcal",
    }
    try:
        unauthorized = client.post(
            "/api/v1/ingest/apple-health/workout",
            json=payload,
        )
        assert unauthorized.status_code == 401

        response = client.post(
            "/api/v1/ingest/apple-health/workout",
            json=payload,
            headers={"X-Ingest-Token": "test-ingest-token"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "success"
        expected_key = workout_external_key(
            "HKWorkoutActivityTypeRunning",
            datetime(2026, 12, 21, 11, 0, tzinfo=UTC),
            datetime(2026, 12, 21, 11, 30, tzinfo=UTC),
        )
        assert body["event_key"] == expected_key
        assert body["local_date"] == "2026-12-21"
        assert body["counts"]["events_upserted"] == 1

        repeated = client.post(
            "/api/v1/ingest/apple-health/workout",
            json=payload,
            headers={"X-Ingest-Token": "test-ingest-token"},
        )
        assert repeated.status_code == 200
        assert repeated.json()["counts"]["raw_new"] == 0
    finally:
        app.dependency_overrides.pop(get_settings, None)

    with session_factory() as session:
        events = session.scalars(
            select(ActivityEvent).where(
                ActivityEvent.kind == "apple_health.workout"
            )
        ).all()
        assert len(events) == 1
        event = events[0]
        assert event.external_key == expected_key
        assert event.details["source_uuid"] == "shortcut-run-1"
        assert event.title == "跑步"
        assert event.local_date.isoformat() == "2026-12-21"
        assert event.details["duration_minutes"] == 30.0
        assert event.details["energy_kcal"] == 260.9
        assert event.details["source_name"] == "iOS Shortcut"


def test_myactivitylog_batch_upload_and_connection_list(client, session_factory) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(
        apple_health_ingest_token="test-ingest-token",
        obsidian_dashboard_path="",
    )
    workouts = [
        {
            "id": "mal-run-1",
            "source": "apple_health",
            "activity_type": "running",
            "start_date": "2026-12-21T19:00:00+08:00",
            "end_date": "2026-12-21T19:30:00+08:00",
            "total_distance_meters": 5000,
            "total_energy_kcal": 260.9,
            "metadata": {"device": "Apple Watch"},
        },
        {
            "id": "mal-strength-1",
            "source": "apple_health",
            "activity_type": "traditional_strength_training",
            "start_date": "2026-12-21T20:00:00+08:00",
            "end_date": "2026-12-21T20:45:00+08:00",
            "total_energy_kcal": 180,
        },
    ]
    try:
        unauthorized = client.post("/api/v1/workouts", json=workouts)
        assert unauthorized.status_code == 401

        response = client.post(
            "/api/v1/workouts",
            json=workouts,
            headers={"X-API-Key": "test-ingest-token"},
        )
        assert response.status_code == 201
        assert response.json() == {
            "status": "imported",
            "imported": 2,
            "updated": 0,
            "skipped": 0,
            "failed": 0,
        }

        listing = client.get(
            "/api/v1/workouts",
            headers={"X-API-Key": "test-ingest-token"},
        )
        assert listing.status_code == 200
        body = listing.json()
        assert body["total"] == 2
        assert [item["activity_type"] for item in body["items"]] == [
            "traditional_strength_training",
            "running",
        ]

        repeated = client.post(
            "/api/v1/workouts",
            json=workouts,
            headers={"X-API-Key": "test-ingest-token"},
        )
        assert repeated.status_code == 201
    finally:
        app.dependency_overrides.pop(get_settings, None)

    with session_factory() as session:
        events = session.scalars(
            select(ActivityEvent).where(
                ActivityEvent.kind == "apple_health.workout"
            )
        ).all()
        assert len(events) == 2
        assert {event.details["source_uuid"] for event in events} == {
            "mal-run-1",
            "mal-strength-1",
        }
        assert {event.title for event in events} == {"跑步", "传统力量训练"}


def test_myactivitylog_dedupes_existing_workout_with_hiit_alias_and_second_drift(
    client,
    session_factory,
) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(
        apple_health_ingest_token="test-ingest-token",
        obsidian_dashboard_path="",
    )
    shortcut_payload = {
        "uuid": "legacy-shortcut-id",
        "type": "HIIT",
        "start": "2026-12-21T19:00:00+08:00",
        "end": "2026-12-21T19:30:00+08:00",
    }
    mal_payload = {
        "id": "mal-history-id",
        "source": "apple_health",
        "activity_type": "hiit",
        "start_date": "2026-12-21T19:00:01+08:00",
        "end_date": "2026-12-21T19:29:59+08:00",
        "total_energy_kcal": 300,
    }
    try:
        first = client.post(
            "/api/v1/ingest/apple-health/workout",
            json=shortcut_payload,
            headers={"X-Ingest-Token": "test-ingest-token"},
        )
        assert first.status_code == 200

        second = client.post(
            "/api/v1/workouts",
            json=mal_payload,
            headers={"X-API-Key": "test-ingest-token"},
        )
        assert second.status_code == 201
    finally:
        app.dependency_overrides.pop(get_settings, None)

    with session_factory() as session:
        events = session.scalars(
            select(ActivityEvent).where(
                ActivityEvent.kind == "apple_health.workout"
            )
        ).all()
        assert len(events) == 1
        assert events[0].details["activity_type"] == "HKWorkoutActivityTypeHighIntensityIntervalTraining"
        assert events[0].title == "高强度间歇训练"
        assert events[0].details["source_uuid"] == "mal-history-id"
        assert events[0].details["energy_kcal"] == 300.0
