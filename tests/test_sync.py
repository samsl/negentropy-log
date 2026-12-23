from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.connectors.base import ConnectorError, ConnectorSchemaError
from app.models import (
    ActivityEvent,
    MetricPoint,
    RawRecord,
    SourceAccount,
    SyncRun,
)
from app.services.sync import sync_leetcode_cn
from tests.helpers import (
    FETCHED_AT,
    FakeConnector,
    make_envelope,
    sample_envelopes,
)


def count(session, model) -> int:
    return session.scalar(select(func.count()).select_from(model))


def test_sync_success_and_second_run_is_idempotent(session_factory) -> None:
    fake = FakeConnector(sample_envelopes(), active_years=[2025, 2026])
    with session_factory() as session:
        first = sync_leetcode_cn(
            session,
            username="alice",
            connector=fake,
            fetched_at=FETCHED_AT,
        )

    assert first.status == "success"
    assert first.counts["raw_new"] == 3
    assert first.counts["metrics_upserted"] == 6
    assert first.counts["events_upserted"] == 2
    assert first.counts["active_years"] == [2025, 2026]

    with session_factory() as session:
        assert count(session, SourceAccount) == 1
        assert count(session, RawRecord) == 3
        assert count(session, MetricPoint) == 6
        assert count(session, ActivityEvent) == 2
        account = session.scalar(select(SourceAccount))
        assert account.external_id == "alice"
        assert account.state["last_sync_run_id"] == first.run_id
        assert account.state["active_years"] == [2025, 2026]

    with session_factory() as session:
        second = sync_leetcode_cn(
            session,
            username="alice",
            connector=FakeConnector(
                sample_envelopes(), active_years=[2025, 2026]
            ),
            fetched_at=FETCHED_AT,
        )

    assert second.counts["raw_new"] == 0
    assert second.counts["metrics_upserted"] == 6
    assert second.counts["events_upserted"] == 2

    with session_factory() as session:
        assert count(session, RawRecord) == 3
        assert count(session, MetricPoint) == 6
        assert count(session, ActivityEvent) == 2
        runs = session.scalars(select(SyncRun).order_by(SyncRun.id)).all()
        assert [run.status for run in runs] == ["success", "success"]


def test_sync_failure_keeps_raw_and_marks_run_failed(session_factory) -> None:
    good_profile = sample_envelopes()[0]
    bad_calendar = make_envelope(
        "calendar",
        {"userCalendar": None},
        year=2026,
        scope="current",
        suffix="bad",
    )
    fake = FakeConnector([good_profile, bad_calendar])

    with session_factory() as session, pytest.raises(ConnectorSchemaError):
        sync_leetcode_cn(
            session,
            username="alice",
            connector=fake,
            fetched_at=FETCHED_AT,
        )

    with session_factory() as session:
        run = session.scalar(select(SyncRun))
        assert run.status == "failed"
        assert run.finished_at is not None
        assert "userCalendar" in (run.error or "")
        assert count(session, RawRecord) == 2
        assert count(session, MetricPoint) == 3
        assert count(session, ActivityEvent) == 0


def test_sync_marks_run_failed_when_pull_fails(session_factory) -> None:
    fake = FakeConnector(
        [],
        pull_error=ConnectorError("upstream is down"),
    )
    with session_factory() as session, pytest.raises(
        ConnectorError, match="upstream is down"
    ):
        sync_leetcode_cn(
            session,
            username="alice",
            connector=fake,
            fetched_at=FETCHED_AT,
        )

    with session_factory() as session:
        run = session.scalar(select(SyncRun))
        assert run.status == "failed"
        assert "upstream is down" in (run.error or "")
        assert count(session, RawRecord) == 0
        assert count(session, MetricPoint) == 0
        assert count(session, SourceAccount) == 1
