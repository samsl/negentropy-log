from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.connectors.douban import _series_and_season, normalize_douban

TZ = ZoneInfo("Asia/Shanghai")


def test_normalize_douban_tv_season_counts_all_episodes() -> None:
    events = normalize_douban(
        {
            "operation": "douban_interests",
            "rows": [
                {
                    "interest_id": "1",
                    "subject_id": "35758380",
                    "title": "黄石 第五季",
                    "type": "tv",
                    "episodes": 14,
                    "duration_minutes": 60,
                    "watched_at": "2026-11-21 11:04:02",
                    "year": "2022",
                    "poster_url": "https://example.test/yellowstone.jpg",
                },
                {
                    "interest_id": "2",
                    "subject_id": "26752088",
                    "title": "我不是药神",
                    "type": "movie",
                    "episodes": None,
                    "duration_minutes": 105,
                    "watched_at": "2026-01-01 10:00:00",
                    "year": "2018",
                    "poster_url": "https://example.test/movie.jpg",
                },
            ],
        },
        fetched_at=datetime(2026, 12, 24, 4, 0, tzinfo=UTC),
        tz=TZ,
    )
    assert len(events) == 2
    tv = next(event for event in events if event.details["media_type"] == "tv")
    movie = next(event for event in events if event.details["media_type"] == "movie")
    assert tv.title == "黄石 第五季"
    assert tv.details["series"] == "黄石"
    assert tv.details["season"] == 5
    assert tv.details["episodes"] == 14
    assert tv.details["watch_minutes"] == 840
    assert tv.local_date.isoformat() == "2026-11-21"
    assert movie.details["media_type"] == "movie"
    assert movie.details["watch_minutes"] == 105
    assert movie.details["poster_url"] == "https://example.test/movie.jpg"


def test_series_and_season_chinese_numerals() -> None:
    assert _series_and_season("黄石 第五季") == ("黄石", 5)
    assert _series_and_season("权力的游戏 第十季") == ("权力的游戏", 10)
    assert _series_and_season("怪奇物语 第五季") == ("怪奇物语", 5)
