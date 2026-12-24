from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from app.connectors.trakt import TraktConnector, normalize_trakt

TZ = ZoneInfo("Asia/Shanghai")
FETCHED_AT = datetime(2026, 12, 21, 6, 0, tzinfo=TZ)


def _token_file(tmp_path: Path) -> Path:
    path = tmp_path / "token.json"
    path.write_text(
        json.dumps(
            {
                "access_token": "access",
                "refresh_token": "refresh",
                "expires_at": 9999999999,
                "token_type": "bearer",
            }
        ),
        encoding="utf-8",
    )
    return path


def test_normalize_trakt_groups_episode_day_and_movie() -> None:
    payload = {
        "operation": "trakt_history",
        "movies": [
            {
                "watched_at": "2026-12-01T10:00:00.000Z",
                "action": "watch",
                "movie": {
                    "title": "Dune",
                    "year": 2021,
                    "runtime": 155,
                    "ids": {"trakt": 1, "slug": "dune-2021", "tmdb": 438631},
                    "images": {
                        "poster": [
                            "walter-r2.trakt.tv/images/movies/000/000/001/posters/thumb/x.jpg.webp"
                        ]
                    },
                },
            }
        ],
        "episodes": [
            {
                "watched_at": "2026-12-02T10:00:00.000Z",
                "action": "watch",
                "episode": {
                    "season": 1,
                    "number": 1,
                    "title": "Pilot",
                    "runtime": 50,
                    "ids": {"trakt": 11},
                },
                "show": {
                    "title": "Test Show",
                    "year": 2020,
                    "ids": {"trakt": 2},
                    "images": {"poster": ["walter-r2.trakt.tv/show.jpg.webp"]},
                },
            },
            {
                "watched_at": "2026-12-02T11:00:00.000Z",
                "action": "watch",
                "episode": {
                    "season": 1,
                    "number": 2,
                    "title": "Second",
                    "runtime": 50,
                    "ids": {"trakt": 12},
                },
                "show": {
                    "title": "Test Show",
                    "year": 2020,
                    "ids": {"trakt": 2},
                    "images": {"poster": ["walter-r2.trakt.tv/show.jpg.webp"]},
                },
            },
        ],
    }

    events = normalize_trakt(payload, fetched_at=FETCHED_AT, tz=TZ)
    movie = next(event for event in events if event.details["media_type"] == "movie")
    show = next(event for event in events if event.details["media_type"] == "tv")

    assert movie.title == "Dune"
    assert movie.local_date.isoformat() == "2026-12-01"
    assert movie.details["watch_minutes"] == 155.0
    assert movie.details["poster_url"].startswith("https://walter-r2.trakt.tv/")
    assert movie.details["ids"]["tmdb"] == 438631

    assert show.title == "Test Show"
    assert show.local_date.isoformat() == "2026-12-02"
    assert show.details["season"] == 1
    assert show.details["episodes"] == 2
    assert show.details["episode_numbers"] == [1, 2]
    assert show.details["watch_minutes"] == 100.0


def test_connector_fetches_paginated_history(tmp_path: Path) -> None:
    token_path = _token_file(tmp_path)
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        if request.url.path == "/sync/history/movies":
            page = int(request.url.params.get("page") or "1")
            if page == 1:
                return httpx.Response(
                    200,
                    json=[
                        {
                            "watched_at": "2026-12-01T10:00:00.000Z",
                            "movie": {"title": "Movie A", "ids": {"trakt": 1}},
                        }
                    ],
                    headers={"X-Pagination-Page-Count": "2"},
                )
            return httpx.Response(
                200,
                json=[
                    {
                        "watched_at": "2026-12-02T10:00:00.000Z",
                        "movie": {"title": "Movie B", "ids": {"trakt": 2}},
                    }
                ],
                headers={"X-Pagination-Page-Count": "2"},
            )
        if request.url.path == "/sync/history/episodes":
            return httpx.Response(
                200,
                json=[
                    {
                        "watched_at": "2026-12-03T10:00:00.000Z",
                        "episode": {"season": 1, "number": 1, "title": "E1"},
                        "show": {"title": "Show", "ids": {"trakt": 3}},
                    }
                ],
                headers={"X-Pagination-Page-Count": "1"},
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    connector = TraktConnector(
        "test-client-id",
        token_path=token_path,
        client=client,
    )
    try:
        result = connector.pull(fetched_at=FETCHED_AT)
    finally:
        client.close()

    assert result.meta["movies"] == 2
    assert result.meta["episodes"] == 1
    assert len(result.envelopes) == 1
    assert len(requests) == 3
    assert result.envelopes[0].payload["operation"] == "trakt_history"
    assert len(result.envelopes[0].payload["movies"]) == 2


def test_trakt_is_primary_and_infuse_fills_missing_dates(session_factory) -> None:
    from app.models import ActivityEvent
    from app.services.ingestion import get_or_create_account
    from app.services.obsidian_export import build_obsidian_dashboard

    generated_at = datetime(2026, 12, 21, 11, 30, tzinfo=TZ)
    with session_factory() as session:
        douban = get_or_create_account(
            session, source="douban", site="movie", external_id="user"
        )
        trakt = get_or_create_account(
            session, source="trakt", site="", external_id="trakt"
        )
        infuse = get_or_create_account(
            session, source="infuse", site="", external_id="local"
        )
        session.add_all(
            [
                ActivityEvent(
                    account_id=douban.id,
                    kind="douban.watched",
                    external_key="douban-old",
                    occurred_at=datetime(2025, 12, 31, 10, 0, tzinfo=UTC),
                    local_date=datetime(2025, 12, 31, tzinfo=TZ).date(),
                    title="Old Movie",
                    details={"media_type": "movie", "series": "Old Movie", "poster_url": ""},
                ),
                ActivityEvent(
                    account_id=trakt.id,
                    kind="trakt.watched",
                    external_key="trakt-1",
                    occurred_at=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
                    local_date=datetime(2026, 12, 1, tzinfo=TZ).date(),
                    title="Trakt Movie",
                    details={"media_type": "movie", "series": "Trakt Movie", "poster_url": ""},
                ),
                ActivityEvent(
                    account_id=trakt.id,
                    kind="trakt.watched",
                    external_key="trakt-2",
                    occurred_at=datetime(2026, 12, 2, 10, 0, tzinfo=UTC),
                    local_date=datetime(2026, 12, 2, tzinfo=TZ).date(),
                    title="Trakt Movie 2",
                    details={"media_type": "movie", "series": "Trakt Movie 2", "poster_url": ""},
                ),
                ActivityEvent(
                    account_id=infuse.id,
                    kind="infuse.watched",
                    external_key="infuse-dup",
                    occurred_at=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
                    local_date=datetime(2026, 12, 1, tzinfo=TZ).date(),
                    title="Infuse Duplicate",
                    details={"media_type": "movie", "series": "", "poster_url": ""},
                ),
                ActivityEvent(
                    account_id=infuse.id,
                    kind="infuse.watched",
                    external_key="infuse-backup",
                    occurred_at=datetime(2026, 12, 3, 10, 0, tzinfo=UTC),
                    local_date=datetime(2026, 12, 3, tzinfo=TZ).date(),
                    title="Infuse Backup",
                    details={"media_type": "movie", "series": "", "poster_url": ""},
                ),
            ]
        )
        session.commit()
        dashboard = build_obsidian_dashboard(
            session, year=2026, generated_at=generated_at
        )

    watching = dashboard["watching"]
    assert watching["has_data"] is True
    assert watching["movies"] == 4
    assert [card["year"] for card in watching["year_cards"]] == [2026, 2025]
    card = next(card for card in watching["year_cards"] if card["year"] == 2026)
    assert card["movies"] == 3
    day_one = next(day for day in watching["days"] if day["date"] == "2026-12-01")
    assert [item["title"] for item in day_one["media"]] == ["Trakt Movie"]
