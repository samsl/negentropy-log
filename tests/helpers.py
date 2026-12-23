from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from app.connectors import LEETCODE_SITE, LEETCODE_SOURCE
from app.connectors.base import ConnectorPullResult, RawEnvelope

FIXTURES_DIR = Path(__file__).parent / "fixtures"
FETCHED_AT = datetime(2026, 12, 19, 6, 0, tzinfo=UTC)
TZ = ZoneInfo("Asia/Shanghai")


def load_data(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def make_envelope(
    operation: str,
    data: dict[str, Any],
    *,
    year: int | None = None,
    scope: str | None = None,
    suffix: str = "",
    fetched_at: datetime | None = None,
) -> RawEnvelope:
    payload: dict[str, Any] = {"operation": operation, "data": data}
    if year is not None:
        payload["year"] = year
    if scope is not None:
        payload["scope"] = scope

    at = fetched_at or FETCHED_AT
    parts = [
        "test",
        operation,
        scope or "",
        str(year or ""),
        at.date().isoformat(),
        suffix,
    ]
    return RawEnvelope(
        external_key=":".join(part for part in parts if part),
        fetched_at=at,
        payload=payload,
        connector_version="test",
    )


def sample_envelopes(*, include_past: bool = False) -> list[RawEnvelope]:
    envelopes = [
        make_envelope("profile", load_data("leetcode_profile.json")),
        make_envelope(
            "calendar",
            load_data("leetcode_calendar_2026.json"),
            year=2026,
            scope="current",
        ),
    ]
    if include_past:
        envelopes.append(
            make_envelope(
                "calendar",
                load_data("leetcode_calendar_2025.json"),
                year=2025,
                scope="year",
            )
        )
    envelopes.append(make_envelope("recent_ac", load_data("leetcode_recent_ac.json")))
    return envelopes


def duolingo_envelope(
    *,
    total_xp: int,
    streak: int,
    fetched_at: datetime,
    suffix: str = "",
) -> RawEnvelope:
    data = load_data("duolingo_profile.json")
    user = data["users"][0]
    user["totalXp"] = total_xp
    user["streak"] = streak
    return make_envelope(
        "profile",
        data,
        suffix=suffix,
        fetched_at=fetched_at,
    )


class FakeConnector:
    connector_version = "test"

    def __init__(
        self,
        envelopes: list[RawEnvelope],
        *,
        source: str = LEETCODE_SOURCE,
        site: str = LEETCODE_SITE,
        active_years: list[int] | None = None,
        meta: dict[str, Any] | None = None,
        pull_error: Exception | None = None,
    ) -> None:
        self.source = source
        self.site = site
        self.envelopes = envelopes
        self.meta = dict(meta or {})
        if active_years is not None:
            self.meta["active_years"] = list(active_years)
        self.pull_error = pull_error
        self.closed = False
        self.pull_calls: list[dict[str, Any]] = []

    def pull(
        self,
        *,
        all_years: bool = False,
        fetched_at: datetime | None = None,
    ) -> ConnectorPullResult:
        self.pull_calls.append({"all_years": all_years, "fetched_at": fetched_at})
        if self.pull_error is not None:
            raise self.pull_error
        return ConnectorPullResult(
            envelopes=list(self.envelopes),
            meta=dict(self.meta),
        )

    def close(self) -> None:
        self.closed = True
