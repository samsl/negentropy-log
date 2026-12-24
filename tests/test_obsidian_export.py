from __future__ import annotations

import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.config import Settings
from app.models import ActivityEvent, MetricPoint, SourceAccount
from app.services.ingestion import get_or_create_account
from app.services.obsidian_export import (
    build_obsidian_dashboard,
    export_obsidian_dashboard,
)
from app.services.sync import sync_source
from tests.helpers import FETCHED_AT, FakeConnector, sample_envelopes

TZ = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 12, 21, 11, 30, tzinfo=TZ)


def _seed_metrics(session) -> None:
    leetcode = get_or_create_account(
        session,
        source="leetcode",
        site="cn",
        external_id="alice",
    )
    duolingo = get_or_create_account(
        session,
        source="duolingo",
        site="",
        external_id="bob",
    )
    apple_health = get_or_create_account(
        session,
        source="apple_health",
        site="",
        external_id="local",
    )
    session.add_all(
        [
            MetricPoint(
                account_id=leetcode.id,
                metric="leetcode.daily_submissions",
                local_date=date(2026, 1, 1),
                value=2.0,
                unit="submissions",
                details={},
            ),
            MetricPoint(
                account_id=leetcode.id,
                metric="leetcode.daily_submissions",
                local_date=date(2026, 1, 3),
                value=5.0,
                unit="submissions",
                details={},
            ),
            MetricPoint(
                account_id=leetcode.id,
                metric="leetcode.current_streak",
                local_date=date(2026, 12, 21),
                value=32.0,
                unit="days",
                details={"year": 2026, "total_active_days": 113},
            ),
            MetricPoint(
                account_id=leetcode.id,
                metric="leetcode.solved_total",
                local_date=date(2026, 12, 21),
                value=415.0,
                unit="problems",
                details={
                    "by_difficulty": {
                        "EASY": {"solved": 115},
                        "MEDIUM": {"solved": 290},
                        "HARD": {"solved": 10},
                    }
                },
            ),
            MetricPoint(
                account_id=leetcode.id,
                metric="leetcode.total_submissions_total",
                local_date=date(2026, 12, 21),
                value=727.0,
                unit="submissions",
                details={},
            ),
            MetricPoint(
                account_id=duolingo.id,
                metric="duolingo.xp_daily",
                local_date=date(2026, 1, 1),
                value=500.0,
                unit="XP",
                details={
                    "derived": False,
                    "source": "xp_summaries",
                    "total_session_seconds": 1800,
                },
            ),
            MetricPoint(
                account_id=duolingo.id,
                metric="duolingo.xp_daily",
                local_date=date(2026, 1, 2),
                value=1000.0,
                unit="XP",
                details={
                    "derived": False,
                    "source": "xp_summaries",
                    "total_session_seconds": 3600,
                },
            ),
            MetricPoint(
                account_id=duolingo.id,
                metric="duolingo.xp_daily",
                local_date=date(2026, 1, 3),
                value=300.0,
                unit="XP",
                details={
                    "derived": False,
                    "source": "xp_summaries",
                    "total_session_seconds": 0,
                },
            ),
            MetricPoint(
                account_id=duolingo.id,
                metric="duolingo.current_streak",
                local_date=date(2026, 12, 21),
                value=656.0,
                unit="days",
                details={
                    "streak_start_date": "2025-03-06",
                    "streak_end_date": "2026-12-21",
                },
            ),
            MetricPoint(
                account_id=duolingo.id,
                metric="duolingo.total_xp",
                local_date=date(2026, 12, 21),
                value=537947.0,
                unit="XP",
                details={},
            ),
            MetricPoint(
                account_id=apple_health.id,
                metric="apple_health.steps_daily",
                local_date=date(2026, 1, 1),
                value=1000.0,
                unit="steps",
                details={"active": True},
            ),
            MetricPoint(
                account_id=apple_health.id,
                metric="apple_health.steps_daily",
                local_date=date(2026, 1, 2),
                value=2000.0,
                unit="steps",
                details={"active": True},
            ),
            MetricPoint(
                account_id=apple_health.id,
                metric="apple_health.steps_daily",
                local_date=date(2026, 1, 3),
                value=3000.0,
                unit="steps",
                details={"active": True},
            ),
            ActivityEvent(
                account_id=apple_health.id,
                kind="apple_health.workout",
                external_key="workout-1",
                occurred_at=datetime(2026, 1, 1, 8, 0, tzinfo=TZ),
                local_date=date(2026, 1, 1),
                title="跑步",
                details={"duration_minutes": 30.0, "energy_kcal": 300.0},
            ),
            ActivityEvent(
                account_id=apple_health.id,
                kind="apple_health.workout",
                external_key="workout-2",
                occurred_at=datetime(2026, 1, 1, 18, 0, tzinfo=TZ),
                local_date=date(2026, 1, 1),
                title="步行",
                details={"duration_minutes": 15.0, "energy_kcal": 80.0},
            ),
            ActivityEvent(
                account_id=apple_health.id,
                kind="apple_health.workout",
                external_key="workout-3",
                occurred_at=datetime(2026, 1, 2, 8, 0, tzinfo=TZ),
                local_date=date(2026, 1, 2),
                title="高强度间歇训练",
                details={"duration_minutes": 20.0, "energy_kcal": 200.0},
            ),
            ActivityEvent(
                account_id=leetcode.id,
                kind="leetcode.accepted_submission",
                external_key="sub-1",
                occurred_at=datetime(2026, 1, 3, 8, 0, tzinfo=TZ),
                local_date=date(2026, 1, 3),
                title="两数之和",
                details={
                    "title": "Two Sum",
                    "translated_title": "两数之和",
                    "title_slug": "two-sum",
                    "question_frontend_id": "1",
                    "difficulty": "EASY",
                },
            ),
        ]
    )
    session.commit()


def test_build_dashboard_contains_both_sources(session_factory) -> None:
    with session_factory() as session:
        _seed_metrics(session)
        dashboard = build_obsidian_dashboard(
            session,
            year=2026,
            generated_at=NOW,
        )

    assert dashboard["version"] == 13
    assert dashboard["year"] == 2026
    assert dashboard["generated_at"] == "2026-12-21T11:30:00+08:00"
    assert len(dashboard["sources"]) == 2

    sources = {source["key"]: source for source in dashboard["sources"]}
    leetcode = sources["leetcode"]
    duolingo = sources["duolingo"]

    assert leetcode["year_active_days"] == 2
    assert leetcode["year_total"] == 7
    assert leetcode["current_streak"] == 32
    assert len(leetcode["days"]) == 365
    assert leetcode["difficulty"] == {"easy": 115, "medium": 290, "hard": 10}
    assert leetcode["days"][0] == {
        "date": "2026-01-01",
        "value": 2,
        "active": True,
        "problems": [],
    }
    assert leetcode["days"][1] == {
        "date": "2026-01-02",
        "value": 0,
        "active": False,
        "problems": [],
    }
    assert leetcode["days"][2]["problems"] == [
        {
            "title": "两数之和",
            "title_slug": "two-sum",
            "frontend_id": "1",
            "difficulty": "EASY",
        }
    ]
    assert leetcode["days"][-1] == {
        "date": "2026-12-31",
        "value": 0,
        "active": False,
        "problems": [],
    }
    assert leetcode["lifetime"] == [
        {"label": "累计通过", "value": 415, "unit": "题"},
        {"label": "累计提交", "value": 727, "unit": "次"},
    ]

    assert duolingo["year_active_days"] == 3
    assert duolingo["year_total"] == 90
    assert duolingo["current_streak"] == 656
    assert duolingo["current_streak_start_date"] == "2025-03-06"
    assert duolingo["current_streak_end_date"] == "2026-12-21"
    assert duolingo["lifetime"] == [
        {"label": "累计学习", "value": 90, "unit": "分钟"}
    ]
    assert duolingo["days"][0]["value"] == 30
    assert duolingo["days"][0]["active"] is True
    assert duolingo["days"][2]["value"] == 0
    assert duolingo["days"][2]["active"] is True
    assert duolingo["unit"] == "分钟"

    health = dashboard["health"]
    assert health["key"] == "apple_health"
    assert health["label"] == "Apple Health"

    heatmap = health["heatmap"]
    assert heatmap["metric"] == "apple_health.workout_minutes_daily"
    assert heatmap["unit"] == "分钟"
    assert heatmap["active_days"] == 2
    assert heatmap["total"] == 65
    assert heatmap["average"] == 32.5
    assert len(heatmap["days"]) == 365
    assert heatmap["days"][0] == {
        "date": "2026-01-01",
        "value": 45,
        "active": True,
        "workout_count": 2,
        "workouts": [
            {
                "title": "跑步",
                "start_time": "08:00",
                "duration_minutes": 30,
                "energy_kcal": 300,
            },
            {
                "title": "步行",
                "start_time": "18:00",
                "duration_minutes": 15,
                "energy_kcal": 80,
            },
        ],
    }
    assert heatmap["days"][1] == {
        "date": "2026-01-02",
        "value": 20,
        "active": True,
        "workout_count": 1,
        "workouts": [
            {
                "title": "高强度间歇训练",
                "start_time": "08:00",
                "duration_minutes": 20,
                "energy_kcal": 200,
            }
        ],
    }
    assert heatmap["days"][3] == {
        "date": "2026-01-04",
        "value": 0,
        "active": False,
        "workout_count": 0,
        "workouts": [],
    }

    assert health["steps"] == {
        "unit": "步",
        "active_days": 3,
        "total": 6000,
        "average": 2000,
    }
    assert health["workouts"] == {
        "count": 3,
        "days": 2,
        "minutes": 65,
        "energy_kcal": 580,
        "average_energy_kcal": 193.3,
    }


def test_build_dashboard_creation_has_douyin_days(session_factory) -> None:
    with session_factory() as session:
        _seed_metrics(session)
        douyin = get_or_create_account(
            session,
            source="douyin",
            site="",
            external_id="local",
        )
        session.add_all(
            [
                ActivityEvent(
                    account_id=douyin.id,
                    kind="douyin.video_published",
                    external_key="douyin-1",
                    occurred_at=datetime(2026, 1, 5, 10, 0, tzinfo=TZ),
                    local_date=date(2026, 1, 5),
                    title="第一条视频",
                    details={
                        "status": "公开",
                        "metrics": {"views": "1000", "follower_gain": "5"},
                    },
                ),
                ActivityEvent(
                    account_id=douyin.id,
                    kind="douyin.video_published",
                    external_key="douyin-2",
                    occurred_at=datetime(2026, 1, 5, 18, 0, tzinfo=TZ),
                    local_date=date(2026, 1, 5),
                    title="第二条视频",
                    details={
                        "status": "自见",
                        "metrics": {"views": "2000", "follower_gain": "7"},
                    },
                ),
                ActivityEvent(
                    account_id=douyin.id,
                    kind="douyin.video_published",
                    external_key="douyin-3",
                    occurred_at=datetime(2026, 1, 7, 8, 0, tzinfo=TZ),
                    local_date=date(2026, 1, 7),
                    title="第三条视频",
                    details={
                        "status": "公开",
                        "metrics": {"views": "500", "follower_gain": "3"},
                    },
                ),
            ]
        )
        session.commit()
        dashboard = build_obsidian_dashboard(
            session,
            year=2026,
            generated_at=NOW,
        )

    source = dashboard["creation"]["sources"][0]
    assert source["key"] == "douyin"
    assert source["total"] == 3
    assert source["active_days"] == 2
    assert source["total_views"] == 3500
    assert source["follower_gain"] == 15
    assert len(source["days"]) == 365
    day = next(item for item in source["days"] if item["date"] == "2026-01-05")
    assert day["value"] == 3000
    assert day["upload_count"] == 2
    assert day["active"] is True
    assert day["videos"] == [
        {
            "title": "第一条视频",
            "time": "10:00",
            "status": "公开",
            "views": 1000,
        },
        {
            "title": "第二条视频",
            "time": "18:00",
            "status": "自见",
            "views": 2000,
        },
    ]


def test_build_dashboard_xiaohongshu_days(session_factory) -> None:
    with session_factory() as session:
        _seed_metrics(session)
        xiaohongshu = get_or_create_account(
            session,
            source="xiaohongshu",
            site="",
            external_id="local",
        )
        session.add_all(
            [
                ActivityEvent(
                    account_id=xiaohongshu.id,
                    kind="xiaohongshu.note_published",
                    external_key="xhs-1",
                    occurred_at=datetime(2026, 1, 5, 9, 0, tzinfo=TZ),
                    local_date=date(2026, 1, 5),
                    title="第一篇笔记",
                    details={
                        "status": "公开",
                        "metrics": {
                            "views": "100",
                            "likes": "5",
                            "favorites": "2",
                            "comments": "1",
                            "shares": "3",
                            "follower_gain": "1",
                            "impressions": "1000",
                        },
                    },
                ),
                ActivityEvent(
                    account_id=xiaohongshu.id,
                    kind="xiaohongshu.note_published",
                    external_key="xhs-2",
                    occurred_at=datetime(2026, 1, 5, 18, 0, tzinfo=TZ),
                    local_date=date(2026, 1, 5),
                    title="第二篇笔记",
                    details={
                        "status": "公开",
                        "metrics": {
                            "views": "200",
                            "likes": "7",
                            "favorites": "4",
                            "comments": "2",
                            "shares": "1",
                            "follower_gain": "2",
                            "impressions": "2000",
                        },
                    },
                ),
            ]
        )
        session.commit()
        dashboard = build_obsidian_dashboard(
            session,
            year=2026,
            generated_at=NOW,
        )

    source = next(
        item for item in dashboard["creation"]["sources"] if item["key"] == "xiaohongshu"
    )
    assert source["key"] == "xiaohongshu"
    assert source["total"] == 2
    assert source["active_days"] == 1
    assert source["total_views"] == 300
    assert source["total_likes"] == 12
    assert source["total_favorites"] == 6
    assert source["total_comments"] == 3
    assert source["total_shares"] == 4
    assert source["follower_gain"] == 3
    assert source["total_impressions"] == 3000
    day = next(item for item in source["days"] if item["date"] == "2026-01-05")
    assert day["value"] == 300
    assert day["upload_count"] == 2
    assert day["active"] is True
    assert day["notes"][0]["title"] == "第一篇笔记"
    assert day["notes"][1]["views"] == 200


def test_build_dashboard_gaming_from_psn(session_factory) -> None:
    with session_factory() as session:
        _seed_metrics(session)
        psn = get_or_create_account(
            session,
            source="psn",
            site="",
            external_id="local",
        )
        session.add_all(
            [
                MetricPoint(
                    account_id=psn.id,
                    metric="psn.trophies_total",
                    local_date=date(2026, 1, 2),
                    value=4.0,
                    unit="trophies",
                    details={
                        "trophy_level": 12,
                        "progress": 40,
                        "tier": 2,
                        "platinum": 1,
                        "gold": 1,
                        "silver": 1,
                        "bronze": 1,
                    },
                ),
                MetricPoint(
                    account_id=psn.id,
                    metric="psn.playtime_minutes",
                    local_date=date(2026, 1, 2),
                    value=180.0,
                    unit="minutes",
                    details={
                        "titles": [
                            {
                                "name": "Test Game",
                                "play_minutes": 120,
                                "play_count": 2,
                                "last_played": "2026-01-02T10:00:00+00:00",
                                "platform": "ps5",
                            },
                            {
                                "name": "Test Game",
                                "play_minutes": 30,
                                "play_count": 1,
                                "last_played": "2026-01-01T10:00:00+00:00",
                                "platform": "ps4",
                            },
                            {
                                "name": "Other Game",
                                "play_minutes": 30,
                                "play_count": 1,
                                "last_played": "2026-01-01T10:00:00+00:00",
                                "platform": "ps5",
                            },
                        ]
                    },
                ),
                MetricPoint(
                    account_id=psn.id,
                    metric="psn.games_played",
                    local_date=date(2026, 1, 2),
                    value=2.0,
                    unit="games",
                    details={},
                ),
            ]
        )
        session.commit()
        dashboard = build_obsidian_dashboard(session, year=2026, generated_at=NOW)

    gaming = dashboard["gaming"]
    assert gaming["has_data"] is True
    assert gaming["games_played"] == 2
    assert gaming["trophy_level"] == 12
    assert gaming["trophies"]["total"] == 4
    assert gaming["playtime_hours"] == 3.0
    assert gaming["recent_games"][0]["name"] == "Test Game"
    assert gaming["top_games"][0]["play_minutes"] == 150


def test_build_dashboard_watching_from_infuse(session_factory) -> None:
    with session_factory() as session:
        _seed_metrics(session)
        infuse = get_or_create_account(
            session,
            source="infuse",
            site="local",
            external_id="local",
        )
        session.add_all(
            [
                ActivityEvent(
                    account_id=infuse.id,
                    kind="infuse.watched",
                    external_key="infuse-file:movie",
                    occurred_at=datetime(2026, 1, 5, 20, 0, tzinfo=TZ),
                    local_date=date(2026, 1, 5),
                    title="Test Movie",
                    details={"media_type": "movie"},
                ),
                ActivityEvent(
                    account_id=infuse.id,
                    kind="infuse.watched",
                    external_key="infuse-file:episode",
                    occurred_at=datetime(2026, 1, 6, 21, 0, tzinfo=TZ),
                    local_date=date(2026, 1, 6),
                    title="Test.Show.S01E02.Episode.Title",
                    details={"media_type": "video"},
                ),
            ]
        )
        session.commit()
        dashboard = build_obsidian_dashboard(
            session,
            year=2026,
            generated_at=NOW,
        )

    watching = dashboard["watching"]
    assert watching["has_data"] is True
    assert watching["total"] == 2
    assert watching["movies"] == 1
    assert watching["episodes"] == 1
    assert watching["tv_shows"] == 1
    assert watching["series"] == [{"name": "Test Show", "episodes": 1}]
    day = next(item for item in watching["days"] if item["date"] == "2026-01-06")
    assert day["value"] == 1
    assert day["active"] is True


def test_build_dashboard_dsh_tokens_week(session_factory) -> None:
    with session_factory() as session:
        _seed_metrics(session)
        dsh = get_or_create_account(
            session,
            source="dsh",
            site="",
            external_id="local",
        )
        session.add_all(
            [
                MetricPoint(
                    account_id=dsh.id,
                    metric="dsh.tokens_daily",
                    local_date=date(2026, 12, 21),
                    value=400.0,
                    unit="tokens",
                    details={"output_tokens": 40, "cache_read_tokens": 300},
                ),
                MetricPoint(
                    account_id=dsh.id,
                    metric="dsh.tokens_daily",
                    local_date=date(2026, 12, 22),
                    value=10.0,
                    unit="tokens",
                    details={},
                ),
                MetricPoint(
                    account_id=dsh.id,
                    metric="dsh.tokens_daily",
                    local_date=date(2026, 12, 23),
                    value=20.0,
                    unit="tokens",
                    details={},
                ),
            ]
        )
        session.commit()
        dashboard = build_obsidian_dashboard(
            session,
            year=2026,
            generated_at=datetime(2026, 12, 23, 11, 30, tzinfo=TZ),
        )

    tokens = dashboard["dsh_tokens"]
    assert tokens["week_start"] == "2026-12-21"
    assert tokens["week_end"] == "2026-12-27"
    assert tokens["total"] == 430
    assert tokens["has_data"] is True
    assert tokens["days"][0]["value"] == 400
    assert tokens["days"][0]["active"] is True
    assert tokens["days"][2]["value"] == 20
    assert tokens["days"][3]["value"] is None
    assert tokens["days"][3]["active"] is False


def test_build_dashboard_reports_expired_auth(session_factory) -> None:
    with session_factory() as session:
        _seed_metrics(session)
        accounts = {
            account.source: account
            for account in session.scalars(select(SourceAccount))
        }
        accounts["leetcode"].state = {
            **accounts["leetcode"].state,
            "auth_status": "expired",
        }
        accounts["duolingo"].state = {
            **accounts["duolingo"].state,
            "auth_status": "expired",
        }
        session.commit()

        dashboard = build_obsidian_dashboard(
            session,
            year=2026,
            generated_at=NOW,
        )

    assert [alert["source"] for alert in dashboard["alerts"]] == [
        "leetcode",
        "duolingo",
    ]
    assert "LEETCODE_CN_SESSION" in dashboard["alerts"][0]["message"]
    assert "DUOLINGO_JWT" in dashboard["alerts"][1]["message"]


def test_export_writes_json_atomically(session_factory, tmp_path) -> None:
    target = tmp_path / "project" / "negentropy-dashboard.json"
    with session_factory() as session:
        _seed_metrics(session)
        summary = export_obsidian_dashboard(
            session,
            path=target,
            year=2026,
            generated_at=NOW,
        )

    assert summary["path"] == str(target)
    assert summary["sources"] == [
        {"key": "leetcode", "active_days": 2, "current_streak": 32},
        {"key": "duolingo", "active_days": 3, "current_streak": 656},
    ]
    assert summary["health"] == {
        "workout_days": 2,
        "workout_minutes": 65,
        "workouts": 3,
        "step_active_days": 3,
        "steps": 6000,
    }
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["year"] == 2026
    assert payload["sources"][1]["label"] == "Duolingo"
    assert not list(target.parent.glob(".*.tmp"))


def test_sync_source_exports_dashboard_when_path_configured(
    session_factory,
    tmp_path,
) -> None:
    target = tmp_path / "dashboard.json"
    settings = Settings(obsidian_dashboard_path=str(target))
    with session_factory() as session:
        sync_source(
            session,
            source="leetcode",
            username="alice",
            connector=FakeConnector(sample_envelopes()),
            settings=settings,
            fetched_at=FETCHED_AT,
        )

    payload = json.loads(target.read_text(encoding="utf-8"))
    assert {source["key"] for source in payload["sources"]} == {
        "leetcode",
        "duolingo",
    }
