from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.connectors import (
    APPLE_HEALTH_SOURCE,
    DOUYIN_SOURCE,
    DSH_SOURCE,
    DUOLINGO_SOURCE,
    LEETCODE_SOURCE,
    XIAOHONGSHU_SOURCE,
)
from app.models import ActivityEvent, MetricPoint, RawRecord, SourceAccount


@dataclass(frozen=True)
class _SourceConfig:
    key: str
    label: str
    badge: str
    daily_metric: str
    streak_metric: str
    unit: str
    lifetime_metrics: tuple[tuple[str, str, str], ...]
    daily_mode: str = "value"
    include_difficulty: bool = False
    include_problems: bool = False


_SOURCES = (
    _SourceConfig(
        key=LEETCODE_SOURCE,
        label="LeetCode",
        badge="LC",
        daily_metric="leetcode.daily_submissions",
        streak_metric="leetcode.current_streak",
        unit="次提交",
        lifetime_metrics=(
            ("leetcode.solved_total", "累计通过", "题"),
            ("leetcode.total_submissions_total", "累计提交", "次"),
        ),
        include_difficulty=True,
        include_problems=True,
    ),
    _SourceConfig(
        key=DUOLINGO_SOURCE,
        label="Duolingo",
        badge="DUO",
        daily_metric="duolingo.xp_daily",
        streak_metric="duolingo.current_streak",
        unit="分钟",
        lifetime_metrics=(),
        daily_mode="session_minutes",
    ),
)


def _number(value: float) -> int | float:
    rounded = round(float(value), 2)
    return int(rounded) if rounded.is_integer() else rounded


def _minutes(value: float) -> int | float:
    rounded = round(float(value), 1)
    return int(rounded) if rounded.is_integer() else rounded


def _safe_int(value: object) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _latest_metric(
    session: Session,
    *,
    source: str,
    metric: str,
) -> MetricPoint | None:
    return session.scalar(
        select(MetricPoint)
        .join(SourceAccount, SourceAccount.id == MetricPoint.account_id)
        .where(
            SourceAccount.source == source,
            MetricPoint.metric == metric,
        )
        .order_by(
            MetricPoint.local_date.desc(),
            MetricPoint.updated_at.desc(),
        )
        .limit(1)
    )


def _lifetime_learning_minutes(session: Session) -> int | float:
    points = session.scalars(
        select(MetricPoint)
        .join(SourceAccount, SourceAccount.id == MetricPoint.account_id)
        .where(
            SourceAccount.source == DUOLINGO_SOURCE,
            MetricPoint.metric == "duolingo.xp_daily",
        )
    )
    seconds = 0
    for point in points:
        details = point.details if isinstance(point.details, dict) else {}
        seconds += _safe_int(details.get("total_session_seconds"))
    return _minutes(seconds / 60)


def _lifetime_stats(
    session: Session,
    config: _SourceConfig,
) -> list[dict[str, Any]]:
    stats: list[dict[str, Any]] = []
    for metric, label, unit in config.lifetime_metrics:
        point = _latest_metric(session, source=config.key, metric=metric)
        if point is None:
            continue
        stats.append(
            {
                "label": label,
                "value": _number(point.value),
                "unit": unit,
            }
        )
    return stats


def _daily_values(
    session: Session,
    *,
    config: _SourceConfig,
    year: int,
) -> tuple[dict[date, float], float | None, set[date]]:
    start_date = date(year, 1, 1)
    end_date = date(year, 12, 31)
    values = {
        start_date + timedelta(days=offset): 0.0
        for offset in range((end_date - start_date).days + 1)
    }

    if config.daily_mode == "session_minutes":
        points = session.scalars(
            select(MetricPoint)
            .join(SourceAccount, SourceAccount.id == MetricPoint.account_id)
            .where(
                SourceAccount.source == config.key,
                MetricPoint.metric == config.daily_metric,
                MetricPoint.local_date >= start_date,
                MetricPoint.local_date <= end_date,
            )
        )
        seconds: dict[date, int] = {day: 0 for day in values}
        active_dates: set[date] = set()
        for point in points:
            details = (
                point.details
                if isinstance(point.details, dict)
                else {}
            )
            point_seconds = _safe_int(details.get("total_session_seconds"))
            seconds[point.local_date] = (
                seconds.get(point.local_date, 0)
                + point_seconds
            )
            if point.value > 0 or point_seconds > 0:
                active_dates.add(point.local_date)
        values = {
            day: round(value / 60, 1)
            for day, value in seconds.items()
        }
        return values, _minutes(sum(seconds.values()) / 60), active_dates

    rows = session.execute(
        select(MetricPoint.local_date, func.sum(MetricPoint.value))
        .join(SourceAccount, SourceAccount.id == MetricPoint.account_id)
        .where(
            SourceAccount.source == config.key,
            MetricPoint.metric == config.daily_metric,
            MetricPoint.local_date >= start_date,
            MetricPoint.local_date <= end_date,
        )
        .group_by(MetricPoint.local_date)
    ).all()
    for day, value in rows:
        values[day] = values.get(day, 0.0) + float(value or 0.0)
    return values, None, {day for day, value in values.items() if value > 0}


def _problems_by_date(
    session: Session,
    *,
    year: int,
) -> dict[date, list[dict[str, Any]]]:
    start_date = date(year, 1, 1)
    end_date = date(year, 12, 31)
    events = session.scalars(
        select(ActivityEvent)
        .join(SourceAccount, SourceAccount.id == ActivityEvent.account_id)
        .where(
            SourceAccount.source == LEETCODE_SOURCE,
            ActivityEvent.kind == "leetcode.accepted_submission",
            ActivityEvent.local_date >= start_date,
            ActivityEvent.local_date <= end_date,
        )
        .order_by(ActivityEvent.occurred_at, ActivityEvent.id)
    )
    by_date: dict[date, list[dict[str, Any]]] = {}
    seen: set[tuple[date, str]] = set()
    for event in events:
        details = event.details if isinstance(event.details, dict) else {}
        slug = details.get("title_slug")
        dedupe_key = str(slug or event.title or event.external_key)
        marker = (event.local_date, dedupe_key)
        if marker in seen:
            continue
        seen.add(marker)
        title = (
            details.get("translated_title")
            or event.title
            or details.get("title")
            or "Unknown"
        )
        by_date.setdefault(event.local_date, []).append(
            {
                "title": str(title),
                "title_slug": slug,
                "frontend_id": details.get("question_frontend_id"),
                "difficulty": details.get("difficulty"),
            }
        )
    return by_date


def _difficulty_breakdown(session: Session) -> dict[str, int] | None:
    point = _latest_metric(
        session,
        source=LEETCODE_SOURCE,
        metric="leetcode.solved_total",
    )
    if point is None or not isinstance(point.details, dict):
        return None
    by_difficulty = point.details.get("by_difficulty")
    if not isinstance(by_difficulty, dict):
        return None
    result: dict[str, int] = {}
    for key, label in (
        ("EASY", "easy"),
        ("MEDIUM", "medium"),
        ("HARD", "hard"),
    ):
        node = by_difficulty.get(key)
        if isinstance(node, dict):
            result[label] = _safe_int(node.get("solved"))
    return result or None


_AUTH_ALERTS = (
    (
        LEETCODE_SOURCE,
        "LeetCode 登录态需要更新",
        (
            "LEETCODE_CN_SESSION / LEETCODE_CN_CSRF_TOKEN 已失效；"
            "公开提交日历和 streak 仍在更新，题目难度明细暂停。"
        ),
    ),
    (
        DUOLINGO_SOURCE,
        "Duolingo JWT 需要更新",
        "DUOLINGO_JWT 已失效；公开资料仍在更新，每日学习时长暂停。",
    ),
)


def _auth_alerts(session: Session) -> list[dict[str, str]]:
    alerts: list[dict[str, str]] = []
    for source, title, message in _AUTH_ALERTS:
        account = session.scalar(
            select(SourceAccount)
            .where(SourceAccount.source == source)
            .order_by(SourceAccount.id)
            .limit(1)
        )
        state = account.state if account and isinstance(account.state, dict) else {}
        if state.get("auth_status") == "expired":
            alerts.append(
                {
                    "source": source,
                    "level": "warning",
                    "title": title,
                    "message": message,
                }
            )
    return alerts


def _health_payload(
    session: Session,
    *,
    year: int,
    tz: tzinfo,
) -> dict[str, Any]:
    start_date = date(year, 1, 1)
    end_date = date(year, 12, 31)
    day_range = [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
    ]
    steps = {day: 0.0 for day in day_range}
    rows = session.execute(
        select(MetricPoint.local_date, func.sum(MetricPoint.value))
        .join(SourceAccount, SourceAccount.id == MetricPoint.account_id)
        .where(
            SourceAccount.source == APPLE_HEALTH_SOURCE,
            MetricPoint.metric == "apple_health.steps_daily",
            MetricPoint.local_date >= start_date,
            MetricPoint.local_date <= end_date,
        )
        .group_by(MetricPoint.local_date)
    ).all()
    for day, value in rows:
        steps[day] = steps.get(day, 0.0) + float(value or 0.0)

    workouts = session.scalars(
        select(ActivityEvent)
        .join(SourceAccount, SourceAccount.id == ActivityEvent.account_id)
        .where(
            SourceAccount.source == APPLE_HEALTH_SOURCE,
            ActivityEvent.kind == "apple_health.workout",
            ActivityEvent.local_date >= start_date,
            ActivityEvent.local_date <= end_date,
        )
        .order_by(ActivityEvent.occurred_at, ActivityEvent.id)
    )
    workout_count = 0
    workout_days: set[date] = set()
    workout_minutes: dict[date, float] = {day: 0.0 for day in day_range}
    workout_counts: dict[date, int] = {day: 0 for day in day_range}
    workouts_by_day: dict[date, list[dict[str, Any]]] = {}
    workout_energy = 0.0
    workout_energy_count = 0
    for event in workouts:
        workout_count += 1
        workout_days.add(event.local_date)
        workout_counts[event.local_date] = workout_counts.get(event.local_date, 0) + 1
        details = event.details if isinstance(event.details, dict) else {}
        duration = details.get("duration_minutes")
        if isinstance(duration, (int, float)) and not isinstance(duration, bool):
            workout_minutes[event.local_date] = (
                workout_minutes.get(event.local_date, 0.0) + float(duration)
            )
        energy = details.get("energy_kcal")
        if isinstance(energy, (int, float)) and not isinstance(energy, bool):
            workout_energy += float(energy)
            workout_energy_count += 1
        workouts_by_day.setdefault(event.local_date, []).append(
            {
                "title": event.title or "运动",
                "start_time": event.occurred_at.astimezone(tz).strftime("%H:%M"),
                "duration_minutes": (
                    _minutes(duration)
                    if isinstance(duration, (int, float))
                    and not isinstance(duration, bool)
                    else None
                ),
                "energy_kcal": (
                    _minutes(energy)
                    if isinstance(energy, (int, float))
                    and not isinstance(energy, bool)
                    else None
                ),
            }
        )

    step_active_dates = {day for day, value in steps.items() if value > 0}
    total_steps = sum(steps.values())
    total_workout_minutes = sum(workout_minutes.values())
    workout_minutes_items = [
        {
            "date": day.isoformat(),
            "value": _minutes(workout_minutes.get(day, 0.0)),
            "active": workout_counts.get(day, 0) > 0,
            "workout_count": workout_counts.get(day, 0),
            "workouts": workouts_by_day.get(day, []),
        }
        for day in day_range
    ]
    return {
        "key": APPLE_HEALTH_SOURCE,
        "label": "Apple Health",
        "badge": "AH",
        "heatmap": {
            "metric": "apple_health.workout_minutes_daily",
            "label": "运动时长",
            "unit": "分钟",
            "active_days": len(workout_days),
            "total": _minutes(total_workout_minutes),
            "average": (
                _minutes(total_workout_minutes / len(workout_days))
                if workout_days
                else 0
            ),
            "days": workout_minutes_items,
        },
        "steps": {
            "unit": "步",
            "active_days": len(step_active_dates),
            "total": _number(total_steps),
            "average": (
                _minutes(total_steps / len(step_active_dates))
                if step_active_dates
                else 0
            ),
        },
        "workouts": {
            "count": workout_count,
            "days": len(workout_days),
            "minutes": _minutes(total_workout_minutes),
            "energy_kcal": _minutes(workout_energy),
            "average_energy_kcal": _minutes(
                workout_energy / workout_energy_count
                if workout_energy_count
                else 0.0
            ),
        },
    }


def _optional_numeric(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "")
    if text in ("", "-"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _creation_payload(
    session: Session,
    *,
    year: int,
    tz: tzinfo,
) -> dict[str, Any]:
    start_date = date(year, 1, 1)
    end_date = date(year, 12, 31)
    day_range = [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
    ]
    videos_by_day: dict[date, list[dict[str, Any]]] = {
        day: [] for day in day_range
    }
    events = session.scalars(
        select(ActivityEvent)
        .join(SourceAccount, SourceAccount.id == ActivityEvent.account_id)
        .where(
            SourceAccount.source == DOUYIN_SOURCE,
            ActivityEvent.kind == "douyin.video_published",
            ActivityEvent.local_date >= start_date,
            ActivityEvent.local_date <= end_date,
        )
        .order_by(ActivityEvent.occurred_at, ActivityEvent.id)
    ).all()
    active_days: set[date] = set()
    views_by_day: dict[date, float] = {day: 0.0 for day in day_range}
    total_views = 0.0
    follower_gain = 0.0
    for event in events:
        details = event.details if isinstance(event.details, dict) else {}
        metrics = (
            details.get("metrics")
            if isinstance(details.get("metrics"), dict)
            else {}
        )
        views = _optional_numeric(metrics.get("views"))
        gained_followers = _optional_numeric(metrics.get("follower_gain"))
        active_days.add(event.local_date)
        if views:
            views_by_day[event.local_date] += views
            total_views += views
        if gained_followers:
            follower_gain += gained_followers
        videos_by_day.setdefault(event.local_date, []).append(
            {
                "title": event.title or "抖音视频",
                "time": event.occurred_at.astimezone(tz).strftime("%H:%M"),
                "status": details.get("status") or "",
                "views": _number(views) if views is not None else None,
            }
        )
    if not events:
        return {"sources": []}
    return {
        "sources": [
            {
                "key": DOUYIN_SOURCE,
                "label": "抖音",
                "badge": "DY",
                "unit": "次",
                "total": len(events),
                "active_days": len(active_days),
                "total_views": _number(total_views),
                "follower_gain": _number(follower_gain),
                "days": [
                    {
                        "date": day.isoformat(),
                        "value": _number(views_by_day.get(day, 0.0)),
                        "active": day in active_days,
                        "upload_count": len(videos_by_day.get(day, [])),
                        "videos": videos_by_day.get(day, []),
                    }
                    for day in day_range
                ],
            }
        ]
    }


def _xiaohongshu_payload(
    session: Session,
    *,
    year: int,
    tz: tzinfo,
) -> dict[str, Any]:
    start_date = date(year, 1, 1)
    end_date = date(year, 12, 31)
    day_range = [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
    ]
    notes_by_day: dict[date, list[dict[str, Any]]] = {
        day: [] for day in day_range
    }
    events = session.scalars(
        select(ActivityEvent)
        .join(SourceAccount, SourceAccount.id == ActivityEvent.account_id)
        .where(
            SourceAccount.source == XIAOHONGSHU_SOURCE,
            ActivityEvent.kind == "xiaohongshu.note_published",
            ActivityEvent.local_date >= start_date,
            ActivityEvent.local_date <= end_date,
        )
        .order_by(ActivityEvent.occurred_at, ActivityEvent.id)
    ).all()
    active_days: set[date] = set()
    views_by_day: dict[date, float] = {day: 0.0 for day in day_range}
    totals = {
        "views": 0.0,
        "impressions": 0.0,
        "likes": 0.0,
        "favorites": 0.0,
        "comments": 0.0,
        "shares": 0.0,
        "follower_gain": 0.0,
    }
    for event in events:
        details = event.details if isinstance(event.details, dict) else {}
        metrics = (
            details.get("metrics")
            if isinstance(details.get("metrics"), dict)
            else {}
        )
        active_days.add(event.local_date)
        values: dict[str, float] = {}
        for key in totals:
            value = _optional_numeric(metrics.get(key))
            if value:
                totals[key] += value
                values[key] = value
        views = values.get("views", 0.0)
        if views:
            views_by_day[event.local_date] += views
        notes_by_day.setdefault(event.local_date, []).append(
            {
                "title": event.title or "小红书笔记",
                "time": event.occurred_at.astimezone(tz).strftime("%H:%M"),
                "status": details.get("status") or "",
                "views": _number(views) if "views" in values else None,
                "likes": _number(values["likes"]) if "likes" in values else None,
            }
        )
    if not events:
        return {"sources": []}
    return {
        "sources": [
            {
                "key": XIAOHONGSHU_SOURCE,
                "label": "小红书",
                "badge": "XHS",
                "unit": "次",
                "total": len(events),
                "active_days": len(active_days),
                "total_views": _number(totals["views"]),
                "total_impressions": _number(totals["impressions"]),
                "total_likes": _number(totals["likes"]),
                "total_favorites": _number(totals["favorites"]),
                "total_comments": _number(totals["comments"]),
                "total_shares": _number(totals["shares"]),
                "follower_gain": _number(totals["follower_gain"]),
                "days": [
                    {
                        "date": day.isoformat(),
                        "value": _number(views_by_day.get(day, 0.0)),
                        "active": day in active_days,
                        "upload_count": len(notes_by_day.get(day, [])),
                        "notes": notes_by_day.get(day, []),
                    }
                    for day in day_range
                ],
            }
        ]
    }


_INFUSE_S_EPISODE = re.compile(
    r"(?:^|[.\s_-])S(\d{1,2})E(\d{1,2})(?:[.\s_-]|$)",
    re.IGNORECASE,
)
_INFUSE_E_EPISODE = re.compile(
    r"(?:^|[.\s_-])E(\d{2,3})(?:[.\s_-]|$)",
    re.IGNORECASE,
)


def _infuse_series(prefix: str) -> str:
    text = prefix.strip(" ._-[]()【】")
    if not text:
        return ""
    if re.search(r"[\u4e00-\u9fff]", text):
        if text.startswith("【") and "】" in text:
            text = text[1 : text.index("】")]
        else:
            text = re.split(r"[.\[\]【】]+", text)[0]
    else:
        text = re.sub(r"[_\s]+", " ", text.replace(".", " "))
    return text.strip(" ._-")[:120]


def _infuse_media(event: ActivityEvent) -> tuple[str, str]:
    details = event.details if isinstance(event.details, dict) else {}
    media_type = str(details.get("media_type") or "video")
    series = str(details.get("series") or "")
    if media_type == "movie":
        text = event.title or ""
        match = _INFUSE_S_EPISODE.search(text) or _INFUSE_E_EPISODE.search(text)
        if match:
            return "episode", _infuse_series(text[: match.start()])
        return "movie", ""
    if media_type == "episode":
        if series:
            return "episode", series
        text = event.title or ""
        if (not text or text == "Infuse episode" or not (
            _INFUSE_S_EPISODE.search(text) or _INFUSE_E_EPISODE.search(text)
        )) and details.get("path"):
            text = Path(str(details["path"])).stem
        match = _INFUSE_S_EPISODE.search(text) or _INFUSE_E_EPISODE.search(text)
        return "episode", _infuse_series(text[: match.start()]) if match else "未识别剧集"
    text = event.title or ""
    if not text and details.get("path"):
        text = Path(str(details["path"])).stem
    match = _INFUSE_S_EPISODE.search(text) or _INFUSE_E_EPISODE.search(text)
    if match:
        return "episode", _infuse_series(text[: match.start()])
    return "movie", ""


def _minutes_to_hours(value: Any) -> float:
    return round(float(value or 0) / 60, 2)


def _psn_daily_heatmap(
    session: Session,
    *,
    year: int,
    tz: tzinfo,
) -> dict[str, Any]:
    start_date = date(year, 1, 1)
    end_date = date(year, 12, 31)
    days = [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
    ]
    values = {day: 0.0 for day in days}
    items_by_day: dict[date, list[dict[str, Any]]] = {day: [] for day in days}
    records = session.scalars(
        select(RawRecord)
        .join(SourceAccount, SourceAccount.id == RawRecord.account_id)
        .where(SourceAccount.source == "psn")
        .order_by(RawRecord.fetched_at, RawRecord.id)
    ).all()
    previous: dict[str, float] | None = None
    baseline_date: date | None = None
    names: dict[str, str] = {}
    for record in records:
        payload = record.payload if isinstance(record.payload, dict) else {}
        if payload.get("operation") != "psn_snapshot":
            continue
        titles = payload.get("titles")
        if not isinstance(titles, list):
            continue
        totals: dict[str, float] = {}
        for title in titles:
            if not isinstance(title, dict):
                continue
            key = str(title.get("title_id") or title.get("name") or "").strip()
            if not key:
                continue
            name = str(title.get("name") or "").strip()
            if name:
                names[key] = name
            totals[key] = totals.get(key, 0.0) + float(title.get("play_minutes") or 0)
        day = record.fetched_at.astimezone(tz).date()
        if previous is None:
            baseline_date = day
        else:
            for key, minutes in totals.items():
                delta = minutes - previous.get(key, 0.0)
                if delta <= 0:
                    continue
                if day in values:
                    values[day] += delta
                    items_by_day[day].append(
                        {
                            "title": names.get(key) or key,
                            "minutes": round(delta, 2),
                        }
                    )
        previous = totals
    has_data = any(values.values())
    return {
        "has_data": has_data,
        "year": year,
        "since": baseline_date.isoformat() if baseline_date else "",
        "days": [
            {
                "date": day.isoformat(),
                "value": round(values.get(day, 0.0), 2),
                "active": values.get(day, 0.0) > 0,
                "games": items_by_day.get(day, []),
            }
            for day in days
        ],
    }


def _gaming_payload(
    session: Session,
    *,
    year: int,
    tz: tzinfo,
) -> dict[str, Any]:
    trophies = _latest_metric(session, source="psn", metric="psn.trophies_total")
    playtime = _latest_metric(session, source="psn", metric="psn.playtime_minutes")
    if trophies is None and playtime is None:
        return {"has_data": False}
    trophy_details = trophies.details if trophies and isinstance(trophies.details, dict) else {}
    playtime_details = (
        playtime.details if playtime and isinstance(playtime.details, dict) else {}
    )
    raw_titles = playtime_details.get("titles")
    if not isinstance(raw_titles, list):
        raw_titles = []
    raw_trophy_titles = playtime_details.get("trophy_titles")
    if not isinstance(raw_trophy_titles, list):
        raw_trophy_titles = []
    trophies_by_name: dict[str, dict[str, Any]] = {}
    for raw_trophy in raw_trophy_titles:
        if not isinstance(raw_trophy, dict):
            continue
        trophy_name = str(raw_trophy.get("name") or "").strip()
        if not trophy_name:
            continue
        current = trophies_by_name.get(trophy_name)
        if current is None or int(raw_trophy.get("progress") or 0) > int(
            current.get("progress") or 0
        ):
            trophies_by_name[trophy_name] = raw_trophy
    grouped: dict[str, dict[str, Any]] = {}
    for raw_title in raw_titles:
        if not isinstance(raw_title, dict):
            continue
        name = str(raw_title.get("name") or "").strip()
        if not name:
            continue
        entry = grouped.setdefault(
            name,
            {
                "name": name,
                "play_minutes": 0.0,
                "play_count": 0,
                "last_played": "",
                "platforms": [],
                "title_ids": [],
                "image_url": str(raw_title.get("image_url") or ""),
            },
        )
        entry["play_minutes"] += float(raw_title.get("play_minutes") or 0)
        entry["play_count"] += int(raw_title.get("play_count") or 0)
        last_played = str(raw_title.get("last_played") or "")
        entry["last_played"] = max(entry["last_played"], last_played)
        platform = str(raw_title.get("platform") or "").strip()
        if platform and platform not in entry["platforms"]:
            entry["platforms"].append(platform)
        title_id = raw_title.get("title_id")
        if title_id is not None and title_id not in entry["title_ids"]:
            entry["title_ids"].append(title_id)
        if not entry.get("image_url") and raw_title.get("image_url"):
            entry["image_url"] = str(raw_title["image_url"])
    games = list(grouped.values())
    for game in games:
        game["play_minutes"] = round(game["play_minutes"], 2)
        game["play_hours"] = _minutes_to_hours(game["play_minutes"])
        trophy = trophies_by_name.get(game["name"])
        if trophy:
            game["trophy"] = {
                "progress": int(trophy.get("progress") or 0),
                "earned": trophy.get("earned") or {},
                "defined": trophy.get("defined") or {},
                "last_updated": trophy.get("last_updated") or "",
                "icon_url": trophy.get("icon_url") or "",
            }
        else:
            game["trophy"] = None
    recent = sorted(
        (game for game in games if game["last_played"]),
        key=lambda game: game["last_played"],
        reverse=True,
    )[:6]
    top = sorted(games, key=lambda game: game["play_minutes"], reverse=True)[:6]
    years: dict[str, list[dict[str, Any]]] = {}
    for game in games:
        year_key = str(game.get("last_played") or "")[:4]
        if year_key.isdigit():
            years.setdefault(year_key, []).append(game)
    game_years = []
    for year_key in sorted(years, reverse=True):
        year_games = sorted(
            years[year_key],
            key=lambda game: game.get("play_minutes") or 0,
            reverse=True,
        )
        year_play_minutes = sum(float(game.get("play_minutes") or 0) for game in year_games)
        year_trophies = sum(
            sum(int(value or 0) for value in ((game.get("trophy") or {}).get("earned") or {}).values())
            for game in year_games
        )
        game_years.append(
            {
                "year": int(year_key),
                "game_count": len(year_games),
                "playtime_minutes": round(year_play_minutes, 2),
                "playtime_hours": _minutes_to_hours(year_play_minutes),
                "trophies": year_trophies,
                "games": year_games,
                "preview_games": [
                    {"name": game["name"], "image_url": game.get("image_url") or ""}
                    for game in year_games[:3]
                ],
            }
        )
    for game in recent + top:
        game.pop("title_ids", None)
    last_played_values: dict[date, float] = {}
    last_played_items: dict[date, list[dict[str, Any]]] = {}
    for game in games:
        raw_date = str(game.get("last_played") or "")
        if not raw_date:
            continue
        try:
            played_day = datetime.fromisoformat(raw_date).astimezone(tz).date()
        except ValueError:
            continue
        if played_day.year != year:
            continue
        minutes = float(game.get("play_minutes") or 0)
        last_played_values[played_day] = last_played_values.get(played_day, 0.0) + minutes
        last_played_items.setdefault(played_day, []).append(
            {
                "title": game.get("name") or "未知游戏",
                "minutes": round(minutes, 2),
            }
        )
    last_played_days = []
    cursor = date(year, 1, 1)
    while cursor.year == year:
        last_played_days.append(
            {
                "date": cursor.isoformat(),
                "value": round(last_played_values.get(cursor, 0.0), 2),
                "active": cursor in last_played_values,
                "games": last_played_items.get(cursor, []),
            }
        )
        cursor += timedelta(days=1)
    return {
        "has_data": True,
        "online_id": trophy_details.get("online_id") or "",
        "trophy_level": int(trophy_details.get("trophy_level", 0) or 0),
        "trophy_progress": int(trophy_details.get("progress", 0) or 0),
        "trophy_tier": int(trophy_details.get("tier", 0) or 0),
        "trophies": {
            "total": int(trophies.value if trophies else 0),
            "platinum": int(trophy_details.get("platinum", 0) or 0),
            "gold": int(trophy_details.get("gold", 0) or 0),
            "silver": int(trophy_details.get("silver", 0) or 0),
            "bronze": int(trophy_details.get("bronze", 0) or 0),
        },
        "games_played": len(games),
        "playtime_minutes": round(float(playtime.value if playtime else 0), 2),
        "playtime_hours": _minutes_to_hours(playtime.value if playtime else 0),
        "recent_games": recent,
        "top_games": top,
        "game_years": game_years,
        "heatmap": _psn_daily_heatmap(session, year=year, tz=tz),
        "last_played_heatmap": {
            "has_data": bool(last_played_values),
            "year": year,
            "days": last_played_days,
        },
    }


def _douban_watching_payload(
    session: Session,
    *,
    year: int,
    tz: tzinfo,
) -> dict[str, Any]:
    start_date = date(year, 1, 1)
    end_date = date(year, 12, 31)
    day_range = [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
    ]
    values = {day: 0.0 for day in day_range}
    day_media: dict[date, list[dict[str, Any]]] = {day: [] for day in day_range}
    events = session.scalars(
        select(ActivityEvent)
        .join(SourceAccount, SourceAccount.id == ActivityEvent.account_id)
        .where(
            SourceAccount.source == "douban",
            ActivityEvent.kind == "douban.watched",
        )
        .order_by(ActivityEvent.local_date, ActivityEvent.id)
    ).all()
    movies = 0
    tv_episodes = 0
    all_series: set[str] = set()
    year_movies = 0
    year_tv_episodes = 0
    year_series: set[str] = set()
    poster_wall: dict[str, str] = {}
    for event in events:
        details = event.details if isinstance(event.details, dict) else {}
        media_type = str(details.get("media_type") or "movie")
        series = str(details.get("series") or details.get("title") or event.title or "")
        episodes = int(details.get("episodes") or 0)
        if media_type == "movie":
            movies += 1
            if event.local_date.year == year:
                year_movies += 1
                poster_url = str(details.get("poster_url") or "").strip()
                if poster_url:
                    poster_wall.setdefault(event.title or "", poster_url)
        else:
            all_series.add(series)
            tv_episodes += episodes
            if event.local_date.year == year:
                year_series.add(series)
                year_tv_episodes += episodes
        if event.local_date in values:
            values[event.local_date] = 1.0
            day_media[event.local_date].append(
                {
                    "title": event.title or "",
                    "media_type": "episode" if media_type == "tv" else "movie",
                    "series": series,
                    "season": details.get("season"),
                    "episode": None,
                    "episodes": episodes if media_type == "tv" else None,
                }
            )
    if not events:
        return {"has_data": False, "key": "douban", "label": "豆瓣"}
    total = len(events)
    douban_days = [
        {
            "date": day.isoformat(),
            "value": _number(values.get(day, 0.0)),
            "active": values.get(day, 0.0) > 0,
            "media": day_media.get(day, []),
        }
        for day in day_range
    ]
    poster_items = [
        {"title": title, "poster_url": url}
        for title, url in sorted(poster_wall.items())
    ]
    return {
        "has_data": True,
        "key": "douban",
        "label": "豆瓣",
        "total": total,
        "movies": movies,
        "tv_shows": len(all_series),
        "episodes": tv_episodes,
        "days": douban_days,
        "poster_wall": poster_items,
        "poster_wall_year": year,
        "year_cards": [
            {
                "year": year,
                "movies": year_movies,
                "tv_shows": len(year_series),
                "episodes": year_tv_episodes,
                "poster_previews": poster_items[:3],
                "poster_wall": poster_items,
            }
        ],
    }


def _watching_payload(
    session: Session,
    *,
    year: int,
    tz: tzinfo,
) -> dict[str, Any]:
    start_date = date(year, 1, 1)
    end_date = date(year, 12, 31)
    day_range = [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
    ]
    values = {day: 0.0 for day in day_range}
    day_media: dict[date, list[dict[str, Any]]] = {day: [] for day in day_range}
    events = session.scalars(
        select(ActivityEvent)
        .join(SourceAccount, SourceAccount.id == ActivityEvent.account_id)
        .where(
            SourceAccount.source == "infuse",
            ActivityEvent.kind == "infuse.watched",
        )
        .order_by(ActivityEvent.occurred_at, ActivityEvent.id)
    ).all()
    movies = 0
    episodes = 0
    series_counts: dict[str, int] = {}
    poster_wall: dict[str, str] = {}
    year_movies = 0
    year_episodes = 0
    year_series: set[str] = set()
    for event in events:
        media_type, series = _infuse_media(event)
        if media_type == "movie":
            movies += 1
            details = event.details if isinstance(event.details, dict) else {}
            poster_url = str(details.get("poster_url") or "").strip()
            if event.local_date.year == year:
                year_movies += 1
                if poster_url:
                    poster_wall.setdefault(event.title or "", poster_url)
        else:
            episodes += 1
            if event.local_date.year == year:
                year_episodes += 1
                if series:
                    year_series.add(series)
            if series:
                series_counts[series] = series_counts.get(series, 0) + 1
        if event.local_date in values:
            values[event.local_date] = 1.0
            details = event.details if isinstance(event.details, dict) else {}
            day_media[event.local_date].append(
                {
                    "title": event.title or "",
                    "media_type": media_type,
                    "series": series,
                    "season": details.get("season"),
                    "episode": details.get("episode"),
                }
            )
    if not events:
        return {"has_data": False, "days": []}
    recent = []
    for event in events[-10:]:
        media_type, series = _infuse_media(event)
        details = event.details if isinstance(event.details, dict) else {}
        recent.append(
            {
                "title": event.title or "",
                "media_type": media_type,
                "series": series,
                "season": details.get("season"),
                "episode": details.get("episode"),
                "date": event.local_date.isoformat(),
            }
        )
    recent.reverse()
    base: dict[str, Any] = {
        "has_data": True,
        "total": len(events),
        "movies": movies,
        "tv_shows": len(series_counts),
        "episodes": episodes,
        "series": [
            {"name": name, "episodes": count}
            for name, count in sorted(
                series_counts.items(), key=lambda item: (-item[1], item[0])
            )
        ],
        "days": [
            {
                "date": day.isoformat(),
                "value": _number(values.get(day, 0.0)),
                "active": values.get(day, 0.0) > 0,
                "media": day_media.get(day, []),
            }
            for day in day_range
        ],
        "recent": recent,
        "poster_wall": [
            {"title": title, "poster_url": url}
            for title, url in sorted(poster_wall.items())
        ],
        "poster_wall_year": year,
        "year_cards": [
            {
                "year": year,
                "movies": year_movies,
                "tv_shows": len(year_series),
                "episodes": year_episodes,
                "poster_previews": [
                    {"title": title, "poster_url": url}
                    for title, url in sorted(poster_wall.items())[:3]
                ],
                "poster_wall": [
                    {"title": title, "poster_url": url}
                    for title, url in sorted(poster_wall.items())
                ],
            }
        ],
    }
    base["sources"] = [{"key": "infuse", "label": "Infuse", **base}]
    douban = _douban_watching_payload(session, year=year, tz=tz)
    if douban.get("has_data"):
        base["sources"].append(douban)
    return {**base}


def _merged_watching_payload(
    session: Session,
    *,
    year: int,
    tz: tzinfo,
) -> dict[str, Any]:
    start_date = date(year, 1, 1)
    end_date = date(year, 12, 31)
    day_range = [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
    ]
    values = {day: 0.0 for day in day_range}
    day_media: dict[date, list[dict[str, Any]]] = {day: [] for day in day_range}
    douban_events = session.scalars(
        select(ActivityEvent)
        .join(SourceAccount, SourceAccount.id == ActivityEvent.account_id)
        .where(
            SourceAccount.source == "douban",
            ActivityEvent.kind == "douban.watched",
        )
        .order_by(ActivityEvent.local_date, ActivityEvent.id)
    ).all()
    infuse_events = session.scalars(
        select(ActivityEvent)
        .join(SourceAccount, SourceAccount.id == ActivityEvent.account_id)
        .where(
            SourceAccount.source == "infuse",
            ActivityEvent.kind == "infuse.watched",
        )
        .order_by(ActivityEvent.local_date, ActivityEvent.id)
    ).all()
    if douban_events:
        latest_douban = max(event.local_date for event in douban_events)
        infuse_events = [
            event for event in infuse_events if event.local_date > latest_douban
        ]
    events = sorted(
        [*douban_events, *infuse_events],
        key=lambda event: (event.local_date, event.id),
    )
    if not events:
        return {"has_data": False}
    year_stats: dict[int, dict[str, Any]] = {}
    movies = 0
    episodes = 0
    watch_minutes = 0.0
    series_counts: dict[str, int] = {}
    recent: list[dict[str, Any]] = []
    for event in events:
        details = event.details if isinstance(event.details, dict) else {}
        is_infuse = event.kind == "infuse.watched"
        if is_infuse:
            media_type, series = _infuse_media(event)
            tv = media_type == "episode"
            event_episodes = 1
        else:
            tv = details.get("media_type") == "tv"
            series = str(details.get("series") or details.get("title") or event.title or "")
            event_episodes = int(details.get("episodes") or 0)
        title = event.title or series
        event_watch_minutes = float(details.get("watch_minutes") or 0)
        watch_minutes += event_watch_minutes
        entry = year_stats.setdefault(
            event.local_date.year,
            {"movies": 0, "series": set(), "episodes": 0, "posters": {}, "watch_minutes": 0.0},
        )
        entry["watch_minutes"] += event_watch_minutes
        if tv:
            episodes += event_episodes
            series_counts[series] = series_counts.get(series, 0) + 1
            entry["series"].add(series)
            entry["episodes"] += event_episodes
        else:
            movies += 1
            entry["movies"] += 1
            poster_url = str(details.get("poster_url") or "").strip()
            if poster_url:
                entry["posters"].setdefault(title, poster_url)
        if event.local_date in values:
            values[event.local_date] = 1.0
            day_media[event.local_date].append(
                {
                    "title": title,
                    "media_type": "episode" if tv else "movie",
                    "series": series,
                    "season": details.get("season") if not is_infuse else None,
                    "episode": details.get("episode") if is_infuse else None,
                    "episodes": event_episodes if tv and not is_infuse else None,
                }
            )
        if len(recent) < 10:
            recent.append(
                {
                    "title": title,
                    "media_type": "episode" if tv else "movie",
                    "series": series,
                    "season": details.get("season") if not is_infuse else None,
                    "episode": details.get("episode") if is_infuse else None,
                    "date": event.local_date.isoformat(),
                }
            )
    year_cards = []
    for year_num in sorted(year_stats, reverse=True):
        stats = year_stats[year_num]
        poster_items = [
            {"title": title, "poster_url": url}
            for title, url in sorted(stats["posters"].items())
        ]
        year_cards.append(
            {
                "year": year_num,
                "movies": stats["movies"],
                "tv_shows": len(stats["series"]),
                "episodes": stats["episodes"],
                "watch_minutes": round(stats["watch_minutes"], 2),
                "poster_previews": poster_items[:3],
                "poster_wall": poster_items,
            }
        )
    current_card = next((card for card in year_cards if card["year"] == year), None)
    if current_card is None:
        current_posts: list[dict[str, Any]] = []
        current_year = year
    else:
        current_posts = current_card["poster_wall"]
        current_year = current_card["year"]
    return {
        "has_data": True,
        "key": "infuse",
        "label": "Infuse",
        "total": len(events),
        "movies": movies,
        "tv_shows": len(series_counts),
        "episodes": episodes,
        "watch_minutes": round(watch_minutes, 2),
        "series": [
            {"name": name, "episodes": count}
            for name, count in sorted(
                series_counts.items(), key=lambda item: (-item[1], item[0])
            )
        ],
        "days": [
            {
                "date": day.isoformat(),
                "value": _number(values.get(day, 0.0)),
                "active": values.get(day, 0.0) > 0,
                "media": day_media.get(day, []),
            }
            for day in day_range
        ],
        "recent": recent,
        "poster_wall": current_posts,
        "poster_wall_year": current_year,
        "year_cards": year_cards,
    }


def _dsh_tokens_payload(
    session: Session,
    *,
    generated_at: datetime,
    tz: tzinfo,
) -> dict[str, Any]:
    today = generated_at.astimezone(tz).date()
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)
    points = session.scalars(
        select(MetricPoint)
        .join(SourceAccount, SourceAccount.id == MetricPoint.account_id)
        .where(
            SourceAccount.source == DSH_SOURCE,
            MetricPoint.metric == "dsh.tokens_daily",
            MetricPoint.local_date >= week_start,
            MetricPoint.local_date <= week_end,
        )
    ).all()
    by_day = {point.local_date: point for point in points}
    days: list[dict[str, Any]] = []
    total = 0.0
    has_data = False
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        if day > today:
            days.append(
                {
                    "date": day.isoformat(),
                    "value": None,
                    "active": False,
                    "uncached_input_tokens": None,
                    "output_tokens": None,
                    "cache_read_tokens": None,
                    "cache_write_tokens": None,
                }
            )
            continue
        point = by_day.get(day)
        if point is None:
            value = 0.0
            breakdown: dict[str, Any] = {
                "uncached_input_tokens": 0,
                "output_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
            }
        else:
            has_data = True
            value = float(point.value)
            total += value
            details = point.details if isinstance(point.details, dict) else {}
            breakdown = {
                "uncached_input_tokens": _number(
                    details.get("uncached_input_tokens") or 0
                ),
                "output_tokens": _number(
                    details.get("output_tokens") or 0
                ),
                "cache_read_tokens": _number(
                    details.get("cache_read_tokens") or 0
                ),
                "cache_write_tokens": _number(
                    details.get("cache_write_tokens") or 0
                ),
            }
        days.append(
            {
                "date": day.isoformat(),
                "value": _number(value),
                "active": value > 0,
                **breakdown,
            }
        )
    return {
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "total": _number(total),
        "unit": "tokens",
        "has_data": has_data,
        "days": days,
    }


def _source_payload(
    session: Session,
    *,
    config: _SourceConfig,
    year: int,
) -> dict[str, Any]:
    days, total_minutes, active_dates = _daily_values(
        session,
        config=config,
        year=year,
    )
    streak = _latest_metric(
        session,
        source=config.key,
        metric=config.streak_metric,
    )
    streak_details = (
        streak.details
        if streak is not None and isinstance(streak.details, dict)
        else {}
    )
    active_days = len(active_dates)
    problems_by_date = (
        _problems_by_date(session, year=year)
        if config.include_problems
        else {}
    )

    day_items: list[dict[str, Any]] = []
    for day, value in sorted(days.items()):
        item: dict[str, Any] = {
            "date": day.isoformat(),
            "value": _minutes(value) if config.daily_mode == "session_minutes" else _number(value),
            "active": day in active_dates,
        }
        if config.include_problems:
            item["problems"] = problems_by_date.get(day, [])
        day_items.append(item)

    lifetime = _lifetime_stats(session, config)
    if config.daily_mode == "session_minutes" and not lifetime:
        lifetime = [
            {
                "label": "累计学习",
                "value": _lifetime_learning_minutes(session),
                "unit": "分钟",
            }
        ]

    payload: dict[str, Any] = {
        "key": config.key,
        "label": config.label,
        "badge": config.badge,
        "unit": config.unit,
        "current_streak": (
            _number(streak.value) if streak is not None else None
        ),
        "current_streak_start_date": streak_details.get("streak_start_date"),
        "current_streak_end_date": streak_details.get("streak_end_date"),
        "year_active_days": active_days,
        "year_total": (
            total_minutes
            if total_minutes is not None
            else _number(sum(days.values()))
        ),
        "lifetime": lifetime,
        "days": day_items,
    }
    if config.include_difficulty:
        payload["difficulty"] = _difficulty_breakdown(session)
    return payload


def build_obsidian_dashboard(
    session: Session,
    *,
    year: int,
    generated_at: datetime,
) -> dict[str, Any]:
    if not 2000 <= year <= 2100:
        raise ValueError("year must be between 2000 and 2100")
    if generated_at.tzinfo is None:
        raise ValueError("generated_at must be timezone-aware")

    creation = _creation_payload(
        session,
        year=year,
        tz=generated_at.tzinfo,
    )
    creation["sources"].extend(
        _xiaohongshu_payload(
            session,
            year=year,
            tz=generated_at.tzinfo,
        ).get("sources", [])
    )
    return {
        "version": 13,
        "generated_at": generated_at.isoformat(timespec="seconds"),
        "year": year,
        "sources": [
            _source_payload(session, config=config, year=year)
            for config in _SOURCES
        ],
        "health": _health_payload(
            session,
            year=year,
            tz=generated_at.tzinfo,
        ),
        "creation": creation,
        "watching": _merged_watching_payload(
            session,
            year=year,
            tz=generated_at.tzinfo,
        ),
        "gaming": _gaming_payload(
            session,
            year=year,
            tz=generated_at.tzinfo,
        ),
        "dsh_tokens": _dsh_tokens_payload(
            session,
            generated_at=generated_at,
            tz=generated_at.tzinfo,
        ),
        "alerts": _auth_alerts(session),
    }


def export_obsidian_dashboard(
    session: Session,
    *,
    path: str | Path,
    year: int,
    generated_at: datetime,
) -> dict[str, Any]:
    dashboard = build_obsidian_dashboard(
        session,
        year=year,
        generated_at=generated_at,
    )
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.tmp")
    try:
        temp.write_text(
            json.dumps(dashboard, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temp, target)
    finally:
        if temp.exists():
            temp.unlink()

    return {
        "path": str(target),
        "year": year,
        "generated_at": dashboard["generated_at"],
        "sources": [
            {
                "key": source["key"],
                "active_days": source["year_active_days"],
                "current_streak": source["current_streak"],
            }
            for source in dashboard["sources"]
        ],
        "health": {
            "workout_days": dashboard["health"]["workouts"]["days"],
            "workout_minutes": dashboard["health"]["workouts"]["minutes"],
            "workouts": dashboard["health"]["workouts"]["count"],
            "step_active_days": dashboard["health"]["steps"]["active_days"],
            "steps": dashboard["health"]["steps"]["total"],
        },
    }
