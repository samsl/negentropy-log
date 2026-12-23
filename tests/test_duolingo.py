from __future__ import annotations

from datetime import UTC, date, datetime

import httpx
import pytest
from sqlalchemy import func, select

from app.connectors import (
    DUOLINGO_SITE,
    DUOLINGO_SOURCE,
    ConnectorSchemaError,
    ConnectorUserNotFound,
    DuolingoConnector,
)
from app.connectors.duolingo import normalize_duolingo
from app.models import (
    ActivityEvent,
    MetricPoint,
    RawRecord,
    SourceAccount,
    SyncRun,
)
from app.services.duolingo_report import build_duolingo_year_summary
from app.services.sync import sync_duolingo
from tests.helpers import (
    FETCHED_AT,
    TZ,
    FakeConnector,
    duolingo_envelope,
    load_data,
    make_envelope,
)


def test_connector_fetches_public_profile() -> None:
    seen: list[tuple[str, str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.url.params["username"]))
        return httpx.Response(200, json=load_data("duolingo_profile.json"))

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as http_client,
        DuolingoConnector(
            "alice",
            timezone="Asia/Shanghai",
            http_client=http_client,
        ) as connector,
    ):
        result = connector.pull(fetched_at=FETCHED_AT)

    assert seen == [("GET", "/2017-06-30/users", "alice")]
    assert result.meta == {"auth_status": "not_configured"}
    assert len(result.envelopes) == 1
    envelope = result.envelopes[0]
    assert envelope.payload["operation"] == "profile"
    assert envelope.payload["data"]["users"][0]["username"] == "alice"
    assert envelope.external_key.startswith("profile:2026-12-19:")


def test_connector_rejects_unknown_user() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"users": []})

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as http_client,
        DuolingoConnector(
            "missing-user",
            timezone="Asia/Shanghai",
            http_client=http_client,
        ) as connector,
        pytest.raises(ConnectorUserNotFound),
    ):
        connector.pull(fetched_at=FETCHED_AT)


def test_connector_rejects_malformed_payload() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": []})

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as http_client,
        DuolingoConnector(
            "alice",
            timezone="Asia/Shanghai",
            http_client=http_client,
        ) as connector,
        pytest.raises(ConnectorSchemaError),
    ):
        connector.pull(fetched_at=FETCHED_AT)


def test_normalize_profile() -> None:
    drafts = normalize_duolingo(
        {
            "operation": "profile",
            "data": load_data("duolingo_profile.json"),
        },
        fetched_at=FETCHED_AT,
        tz=TZ,
    )
    metrics = {draft.metric: draft for draft in drafts}

    assert metrics["duolingo.total_xp"].value == 1234.0
    assert metrics["duolingo.total_xp"].local_date == date(2026, 12, 19)
    assert metrics["duolingo.current_streak"].value == 5.0

    details = metrics["duolingo.total_xp"].details
    assert details["username"] == "alice"
    assert details["user_id"] == 123456
    assert details["courses"][0]["learning_language"] == "es"
    assert details["courses"][0]["xp"] == 1000
    assert metrics["duolingo.current_streak"].details["streak_start_date"] == "2026-12-15"
    assert metrics["duolingo.current_streak"].details["streak_end_date"] == "2026-12-19"


def test_normalize_unknown_user_raises() -> None:
    with pytest.raises(ConnectorUserNotFound):
        normalize_duolingo(
            {"operation": "profile", "data": {"users": []}},
            fetched_at=FETCHED_AT,
            tz=TZ,
        )


def test_sync_duolingo_derives_daily_xp_between_adjacent_days(
    session_factory,
) -> None:
    day1 = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    day2 = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)

    with session_factory() as session:
        first = sync_duolingo(
            session,
            username="alice",
            connector=FakeConnector(
                [duolingo_envelope(total_xp=1200, streak=4, fetched_at=day1)],
                source=DUOLINGO_SOURCE,
                site=DUOLINGO_SITE,
            ),
            fetched_at=day1,
        )

    assert first.status == "success"
    assert first.counts["raw_new"] == 1
    assert first.counts["metrics_upserted"] == 2
    assert first.counts["derived_metrics_upserted"] == 0

    with session_factory() as session:
        second = sync_duolingo(
            session,
            username="alice",
            connector=FakeConnector(
                [duolingo_envelope(total_xp=1234, streak=5, fetched_at=day2)],
                source=DUOLINGO_SOURCE,
                site=DUOLINGO_SITE,
            ),
            fetched_at=day2,
        )

    assert second.status == "success"
    assert second.counts["raw_new"] == 1
    assert second.counts["metrics_upserted"] == 2
    assert second.counts["derived_metrics_upserted"] == 1

    with session_factory() as session:
        account = session.scalar(select(SourceAccount))
        assert account.source == "duolingo"
        assert account.site == ""
        assert account.external_id == "alice"

        total_xp_points = session.scalars(
            select(MetricPoint).where(MetricPoint.metric == "duolingo.total_xp")
        ).all()
        assert len(total_xp_points) == 2

        daily = session.scalar(
            select(MetricPoint).where(MetricPoint.metric == "duolingo.xp_daily")
        )
        assert daily is not None
        assert daily.local_date == date(2026, 12, 19)
        assert daily.value == 34.0
        assert daily.details["derived"] is True
        assert daily.details["previous_date"] == "2026-12-18"

        assert session.scalar(select(func.count()).select_from(RawRecord)) == 2
        assert session.scalar(select(func.count()).select_from(ActivityEvent)) == 0
        runs = session.scalars(select(SyncRun).order_by(SyncRun.id)).all()
        assert [run.status for run in runs] == ["success", "success"]


def test_sync_duolingo_does_not_derive_xp_across_missing_day(
    session_factory,
) -> None:
    day1 = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
    day3 = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)

    with session_factory() as session:
        first = sync_duolingo(
            session,
            username="alice",
            connector=FakeConnector(
                [duolingo_envelope(total_xp=1200, streak=4, fetched_at=day1)],
                source=DUOLINGO_SOURCE,
                site=DUOLINGO_SITE,
            ),
            fetched_at=day1,
        )
        second = sync_duolingo(
            session,
            username="alice",
            connector=FakeConnector(
                [duolingo_envelope(total_xp=1234, streak=5, fetched_at=day3)],
                source=DUOLINGO_SOURCE,
                site=DUOLINGO_SITE,
            ),
            fetched_at=day3,
        )

    assert first.counts["derived_metrics_upserted"] == 0
    assert second.counts["derived_metrics_upserted"] == 0

    with session_factory() as session:
        daily = session.scalar(
            select(MetricPoint).where(MetricPoint.metric == "duolingo.xp_daily")
        )
        assert daily is None
        assert session.scalar(select(func.count()).select_from(MetricPoint)) == 4


def test_connector_fetches_xp_summaries_with_jwt() -> None:
    seen: list[tuple] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/2017-06-30/users":
            seen.append(("profile", request.headers.get("authorization")))
            return httpx.Response(200, json=load_data("duolingo_profile.json"))
        if request.url.path == "/2017-06-30/users/123456/xp_summaries":
            seen.append(
                (
                    "xp_summaries",
                    request.headers.get("authorization"),
                    request.url.params.get("startDate"),
                )
            )
            return httpx.Response(
                200, json=load_data("duolingo_xp_summaries.json")
            )
        raise AssertionError(f"Unexpected path: {request.url.path}")

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as http_client,
        DuolingoConnector(
            "alice",
            jwt="test-jwt",
            timezone="Asia/Shanghai",
            http_client=http_client,
        ) as connector,
    ):
        result = connector.pull(fetched_at=FETCHED_AT)

    assert [env.payload["operation"] for env in result.envelopes] == [
        "profile",
        "xp_summaries",
    ]
    assert seen[0] == ("profile", None)
    assert seen[1] == ("xp_summaries", "Bearer test-jwt", "1970-01-01")
    assert result.envelopes[1].payload["start_date"] == "1970-01-01"


def test_connector_falls_back_when_jwt_expired() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/2017-06-30/users":
            return httpx.Response(200, json=load_data("duolingo_profile.json"))
        if request.url.path.endswith("/xp_summaries"):
            return httpx.Response(401)
        raise AssertionError(f"Unexpected path: {request.url.path}")

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as http_client,
        DuolingoConnector(
            "alice",
            jwt="expired-jwt",
            timezone="Asia/Shanghai",
            http_client=http_client,
        ) as connector,
    ):
        result = connector.pull(fetched_at=FETCHED_AT)

    assert [env.payload["operation"] for env in result.envelopes] == ["profile"]
    assert result.meta["auth_status"] == "expired"
    assert "JWT is invalid or expired" in result.meta["auth_error"]


def test_normalize_xp_summaries() -> None:
    drafts = normalize_duolingo(
        {
            "operation": "xp_summaries",
            "data": load_data("duolingo_xp_summaries.json"),
        },
        fetched_at=FETCHED_AT,
        tz=TZ,
    )
    assert len(drafts) == 4

    by_date = {draft.local_date: draft for draft in drafts}
    assert by_date[date(2026, 12, 16)].value == 0.0
    assert by_date[date(2026, 12, 16)].details["frozen"] is True
    assert by_date[date(2026, 12, 17)].value == 632.0
    assert by_date[date(2026, 12, 19)].value == 500.0

    day = by_date[date(2026, 12, 17)]
    assert day.details["derived"] is False
    assert day.details["source"] == "xp_summaries"
    assert day.details["num_sessions"] == 5
    assert day.details["total_session_seconds"] == 800
    assert day.details["streak_extended"] is True


def test_derived_xp_does_not_overwrite_authoritative_day(
    session_factory,
) -> None:
    from app.services.derived import derive_duolingo_daily_xp
    from app.services.ingestion import get_or_create_account

    with session_factory() as session:
        account = get_or_create_account(
            session,
            source=DUOLINGO_SOURCE,
            site=DUOLINGO_SITE,
            external_id="alice",
        )
        session.add_all(
            [
                MetricPoint(
                    account_id=account.id,
                    metric="duolingo.total_xp",
                    local_date=date(2026, 12, 18),
                    value=1200.0,
                    unit="XP",
                    details={},
                ),
                MetricPoint(
                    account_id=account.id,
                    metric="duolingo.total_xp",
                    local_date=date(2026, 12, 19),
                    value=1234.0,
                    unit="XP",
                    details={},
                ),
                MetricPoint(
                    account_id=account.id,
                    metric="duolingo.xp_daily",
                    local_date=date(2026, 12, 19),
                    value=99.0,
                    unit="XP",
                    details={"derived": False, "source": "xp_summaries"},
                ),
            ]
        )
        session.commit()
        assert derive_duolingo_daily_xp(session, account.id) == 0
        session.commit()

        point = session.scalar(
            select(MetricPoint).where(
                MetricPoint.metric == "duolingo.xp_daily",
                MetricPoint.local_date == date(2026, 12, 19),
            )
        )
        assert point is not None
        assert point.value == 99.0
        assert point.details["derived"] is False


def test_year_summary_from_summaries_history(session_factory) -> None:
    profile = duolingo_envelope(total_xp=1234, streak=5, fetched_at=FETCHED_AT)
    summaries = make_envelope(
        "xp_summaries",
        load_data("duolingo_xp_summaries.json"),
        suffix="xp",
    )
    with session_factory() as session:
        sync_duolingo(
            session,
            username="alice",
            connector=FakeConnector(
                [profile, summaries],
                source=DUOLINGO_SOURCE,
                site=DUOLINGO_SITE,
            ),
            fetched_at=FETCHED_AT,
        )

    with session_factory() as session:
        summary = build_duolingo_year_summary(session, year=2026)

    assert summary.active_days == 3
    assert summary.streak_extended_days == 3
    assert summary.total_xp == 1832.0
    assert summary.sessions == 15
    assert summary.learning_minutes == 38.3
    assert summary.current_streak == 5.0
    assert summary.current_streak_start_date == "2026-12-15"
    assert summary.longest_streak_in_year == 3
    assert summary.first_active_date == date(2026, 12, 17)
    assert summary.last_active_date == date(2026, 12, 19)
    assert len(summary.monthly) == 1
    assert summary.monthly[0].month == "2026-12"
    assert summary.monthly[0].active_days == 3
    assert summary.monthly[0].total_xp == 1832.0
    assert summary.monthly[0].sessions == 15
    assert summary.monthly[0].learning_minutes == 38.3
