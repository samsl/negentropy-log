from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.connectors.base import (
    ConnectorSchemaError,
    ConnectorUserNotFound,
    EventDraft,
    MetricDraft,
)
from app.connectors.leetcode_cn import normalize_leetcode_cn
from tests.helpers import FETCHED_AT, TZ, load_data, make_envelope


def metric_map(drafts) -> dict[str, MetricDraft]:
    return {draft.metric: draft for draft in drafts if isinstance(draft, MetricDraft)}


def test_normalize_profile_snapshot() -> None:
    envelope = make_envelope("profile", load_data("leetcode_profile.json"))
    drafts = normalize_leetcode_cn(envelope.payload, fetched_at=FETCHED_AT, tz=TZ)

    metrics = metric_map(drafts)
    assert {name: value.value for name, value in metrics.items()} == {
        "leetcode.solved_total": 7.0,
        "leetcode.accepted_submissions_total": 10.0,
        "leetcode.total_submissions_total": 15.0,
    }
    assert all(value.local_date == date(2026, 12, 19) for value in metrics.values())

    details = metrics["leetcode.solved_total"].details
    assert details["by_difficulty"]["EASY"]["solved"] == 4
    assert details["by_difficulty"]["HARD"]["accepted_submissions"] == 1
    assert details["by_difficulty"]["MEDIUM"]["total_submissions"] == 5


def test_normalize_current_calendar_emits_daily_counts_and_streak() -> None:
    envelope = make_envelope(
        "calendar",
        load_data("leetcode_calendar_2026.json"),
        year=2026,
        scope="current",
    )
    drafts = normalize_leetcode_cn(envelope.payload, fetched_at=FETCHED_AT, tz=TZ)
    metrics = metric_map(drafts)

    assert {
        (draft.local_date, draft.value)
        for draft in drafts
        if isinstance(draft, MetricDraft)
        and draft.metric == "leetcode.daily_submissions"
    } == {(date(2026, 12, 17), 3.0), (date(2026, 12, 18), 2.0)}

    streak = metrics["leetcode.current_streak"]
    assert streak.value == 2.0
    assert streak.local_date == date(2026, 12, 19)
    assert streak.details["total_active_days"] == 2


def test_normalize_past_calendar_does_not_emit_current_streak() -> None:
    envelope = make_envelope(
        "calendar",
        load_data("leetcode_calendar_2025.json"),
        year=2025,
        scope="year",
    )
    drafts = normalize_leetcode_cn(envelope.payload, fetched_at=FETCHED_AT, tz=TZ)
    metrics = {draft.metric for draft in drafts if isinstance(draft, MetricDraft)}
    assert metrics == {"leetcode.daily_submissions"}
    assert len(drafts) == 2


def test_normalize_recent_accepted_creates_events() -> None:
    envelope = make_envelope("recent_ac", load_data("leetcode_recent_ac.json"))
    drafts = normalize_leetcode_cn(envelope.payload, fetched_at=FETCHED_AT, tz=TZ)
    events = [draft for draft in drafts if isinstance(draft, EventDraft)]

    assert len(events) == 2
    assert {event.external_key for event in events} == {"1001", "1000"}
    first = next(event for event in events if event.external_key == "1001")
    assert first.kind == "leetcode.accepted_submission"
    assert first.title == "两数之和"
    assert first.local_date == date(2026, 12, 18)
    assert first.occurred_at == datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    assert first.details["title_slug"] == "two-sum"


def test_normalize_unknown_user_raises() -> None:
    data = load_data("leetcode_profile.json")
    data["userProfilePublicProfile"] = None
    envelope = make_envelope("profile", data)

    with pytest.raises(ConnectorUserNotFound):
        normalize_leetcode_cn(envelope.payload, fetched_at=FETCHED_AT, tz=TZ)


def test_normalize_unknown_operation_raises() -> None:
    envelope = make_envelope("something_else", {})

    with pytest.raises(ConnectorSchemaError):
        normalize_leetcode_cn(envelope.payload, fetched_at=FETCHED_AT, tz=TZ)
