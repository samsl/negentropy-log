from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self
from zoneinfo import ZoneInfo

import httpx

from app.config import BASE_DIR
from app.connectors.base import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorPullResult,
    ConnectorSchemaError,
    EventDraft,
    RawEnvelope,
)

SOURCE = "douban"
SITE = "movie"
CONNECTOR_VERSION = "douban/1"
EVENT_KIND = "douban.watched"
OPERATION = "douban_interests"
EPISODES_CACHE = BASE_DIR / "data" / "douban" / "episodes_cache.json"
DURATIONS_CACHE = BASE_DIR / "data" / "douban" / "durations_cache.json"
INTERESTS_URL = "https://m.douban.com/rexxar/api/v2/user/{user_id}/interests"
TV_URL = "https://m.douban.com/rexxar/api/v2/tv/{subject_id}"
MOVIE_URL = "https://m.douban.com/rexxar/api/v2/movie/{subject_id}"
ABSTRACT_URL = "https://movie.douban.com/j/subject_abstract?subject_id={subject_id}"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
    "Referer": "https://movie.douban.com/",
    "Accept": "application/json,text/plain,*/*",
}
SEASON_RE = re.compile(r"\s*第([一二三四五六七八九十百零〇两0-9]+)季\s*$")


def _load_episode_cache(path: Path = EPISODES_CACHE) -> dict[str, int]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): int(value) for key, value in data.items() if isinstance(value, int)}


def _save_cache(cache: dict[str, int], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(json.dumps(cache, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    temp.replace(path)


def _save_episode_cache(cache: dict[str, int], path: Path = EPISODES_CACHE) -> None:
    _save_cache(cache, path)


def _duration_minutes(durations: Any) -> int | None:
    if isinstance(durations, list):
        if not durations:
            return None
        text = str(durations[0])
    elif durations:
        text = str(durations)
    else:
        return None
    hours = re.search(r"(\d+)\s*小时", text)
    minutes = re.search(r"(\d+)\s*分钟", text)
    total = 0
    if hours:
        total += int(hours.group(1)) * 60
    if minutes:
        total += int(minutes.group(1))
    return total or None


def _interest_row(interest: dict[str, Any], episodes: int | None, duration: int | None = None) -> dict[str, Any]:
    subject = interest.get("subject") if isinstance(interest.get("subject"), dict) else {}
    return {
        "interest_id": interest.get("id"),
        "subject_id": subject.get("id"),
        "title": subject.get("title") or "",
        "original_title": subject.get("original_title") or "",
        "year": subject.get("year") or "",
        "type": subject.get("type") or "",
        "subtype": subject.get("subtype") or "",
        "episodes": episodes,
        "duration_minutes": duration,
        "watched_at": interest.get("create_time") or "",
        "rating": (interest.get("rating") or {}).get("value"),
        "subject_rating": (subject.get("rating") or {}).get("value"),
        "comment": interest.get("comment") or "",
        "tags": interest.get("tags") or [],
        "poster_url": (subject.get("pic") or {}).get("large") or "",
        "url": subject.get("url") or "",
    }


class DoubanConnector:
    source = SOURCE
    site = SITE
    connector_version = CONNECTOR_VERSION

    def __init__(
        self,
        user_id: str,
        *,
        cookie: str | None = None,
        timeout: float = 20.0,
        episodes_cache: str | Path | None = None,
        durations_cache: str | Path | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.user_id = str(user_id).strip()
        if not self.user_id:
            raise ConnectorAuthError("DOUBAN_USER_ID is not configured")
        self.cookie = (cookie or "").strip() or None
        self.timeout = timeout
        self.episodes_cache_path = (
            Path(episodes_cache).expanduser()
            if episodes_cache is not None
            else EPISODES_CACHE
        )
        self.durations_cache_path = (
            Path(durations_cache).expanduser()
            if durations_cache is not None
            else DURATIONS_CACHE
        )
        self._external_client = client

    def _headers(self) -> dict[str, str]:
        headers = dict(HEADERS)
        if self.cookie:
            headers["Cookie"] = self.cookie
        return headers

    def _client(self) -> httpx.Client:
        if self._external_client is not None:
            return self._external_client
        return httpx.Client(headers=self._headers(), timeout=self.timeout, follow_redirects=True, trust_env=False)

    def _get_json(self, client: httpx.Client, url: str, params: dict[str, Any] | None = None) -> Any:
        try:
            response = client.get(url, params=params)
        except httpx.HTTPError as exc:
            raise ConnectorError(f"Douban request failed: {exc}") from exc
        if response.status_code in {401, 403}:
            raise ConnectorAuthError(
                "Douban rejected the request; the list may be private or require a cookie"
            )
        if response.status_code >= 400:
            raise ConnectorError(f"Douban request returned HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError as exc:
            raise ConnectorError("Douban response is not JSON") from exc

    def _fetch_interests(self, client: httpx.Client) -> list[dict[str, Any]]:
        interests: list[dict[str, Any]] = []
        start = 0
        while True:
            data = self._get_json(
                client,
                INTERESTS_URL.format(user_id=self.user_id),
                {
                    "type": "movie",
                    "status": "done",
                    "start": start,
                    "count": 50,
                },
            )
            if not isinstance(data, dict):
                raise ConnectorSchemaError("Douban interests response must be an object")
            page = data.get("interests") or []
            if not isinstance(page, list):
                raise ConnectorSchemaError("Douban interests must be a list")
            interests.extend(item for item in page if isinstance(item, dict))
            total = int(data.get("total") or 0)
            if not page or start + len(page) >= total:
                break
            start += len(page)
            time.sleep(0.25)
        unique: dict[str, dict[str, Any]] = {}
        for interest in interests:
            subject = interest.get("subject") if isinstance(interest.get("subject"), dict) else {}
            key = str(interest.get("id") or subject.get("id") or "")
            if key:
                unique[key] = interest
        return list(unique.values())

    def _tv_detail(self, client: httpx.Client, subject_id: str) -> tuple[int | None, int | None]:
        try:
            detail = self._get_json(client, TV_URL.format(subject_id=subject_id))
        except ConnectorError:
            return None, None
        if not isinstance(detail, dict):
            return None, None
        count = detail.get("episodes_count")
        try:
            episodes = int(count) if count is not None else None
        except (TypeError, ValueError):
            episodes = None
        return episodes, _duration_minutes(detail.get("durations"))

    def _abstract_detail(self, client: httpx.Client, subject_id: str) -> tuple[int | None, int | None]:
        try:
            data = self._get_json(
                client,
                ABSTRACT_URL.format(subject_id=subject_id),
            )
        except ConnectorError:
            return None, None
        subject = data.get("subject") if isinstance(data, dict) else None
        if not isinstance(subject, dict):
            return None, None
        count = subject.get("episodes_count")
        try:
            episodes = int(count) if count not in (None, "") else None
        except (TypeError, ValueError):
            episodes = None
        return episodes, _duration_minutes(subject.get("duration"))

    def _movie_duration(self, client: httpx.Client, subject_id: str) -> int | None:
        _, duration = self._abstract_detail(client, subject_id)
        return duration

    def pull(
        self,
        *,
        all_years: bool = False,
        fetched_at: datetime | None = None,
    ) -> ConnectorPullResult:
        del all_years
        at = fetched_at or datetime.now(UTC)
        if at.tzinfo is None:
            raise ValueError("fetched_at must be timezone-aware")
        client = self._client()
        close_client = self._external_client is None
        try:
            interests = self._fetch_interests(client)
            cache = _load_episode_cache(self.episodes_cache_path)
            durations = _load_episode_cache(self.durations_cache_path)
            rows: list[dict[str, Any]] = []
            for interest in interests:
                subject = interest.get("subject") if isinstance(interest.get("subject"), dict) else {}
                subject_id = str(subject.get("id") or "")
                episodes: int | None = None
                duration: int | None = None
                if subject_id:
                    duration = durations.get(subject_id)
                    if subject.get("type") == "tv":
                        episodes = cache.get(subject_id)
                        if episodes is None or duration is None:
                            abstract_episodes, abstract_duration = self._abstract_detail(
                                client, subject_id
                            )
                            episodes = episodes if episodes is not None else abstract_episodes
                            duration = duration if duration is not None else abstract_duration
                            if episodes is not None:
                                cache[subject_id] = episodes
                            if duration is not None:
                                durations[subject_id] = duration
                            time.sleep(0.25)
                    elif duration is None:
                        duration = self._movie_duration(client, subject_id)
                        if duration is not None:
                            durations[subject_id] = duration
                        time.sleep(0.25)
                rows.append(_interest_row(interest, episodes, duration))
            _save_episode_cache(cache, self.episodes_cache_path)
            _save_cache(durations, self.durations_cache_path)
        finally:
            if close_client:
                client.close()
        if not rows:
            raise ConnectorError("No watched Douban entries found")
        digest = hashlib.sha256(
            json.dumps(rows, ensure_ascii=False, sort_keys=True, default=str).encode()
        ).hexdigest()
        payload = {
            "operation": OPERATION,
            "user_id": self.user_id,
            "rows": rows,
        }
        return ConnectorPullResult(
            envelopes=[
                RawEnvelope(
                    external_key=f"douban:{digest[:16]}",
                    fetched_at=at,
                    payload=payload,
                    connector_version=self.connector_version,
                )
            ],
            meta={
                "rows": len(rows),
                "movies": sum(1 for row in rows if row["type"] == "movie"),
                "tv": sum(1 for row in rows if row["type"] == "tv"),
            },
        )

    def close(self) -> None:
        return None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def _parse_watched_at(value: str, tz: ZoneInfo, fallback: datetime) -> datetime:
    try:
        naive = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return fallback.astimezone(UTC)
    return naive.replace(tzinfo=tz).astimezone(UTC)


def _series_and_season(title: str) -> tuple[str, int | None]:
    match = SEASON_RE.search(title)
    if not match:
        return title, None
    raw = match.group(1)
    digits = "零一二三四五六七八九"
    if raw.isdigit():
        season = int(raw)
    else:
        total = 0
        current = 0
        for char in raw:
            if char in "十百":
                unit = 10 if char == "十" else 100
                total += (current or 1) * unit
                current = 0
            elif char == "两":
                current = 2
            elif char in digits:
                current = digits.index(char)
        season = total + current
    return title[: match.start()].strip(), season


def normalize_douban(
    payload: dict[str, Any],
    *,
    fetched_at: datetime,
    tz: ZoneInfo,
) -> list[EventDraft]:
    if payload.get("operation") != OPERATION:
        raise ConnectorSchemaError(f"Unknown Douban operation: {payload.get('operation')!r}")
    rows = payload.get("rows")
    if not isinstance(rows, list):
        raise ConnectorSchemaError("Douban rows must be a list")
    drafts: list[EventDraft] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ConnectorSchemaError("Douban row must be an object")
        subject_id = str(row.get("subject_id") or "").strip()
        interest_id = str(row.get("interest_id") or subject_id)
        title = str(row.get("title") or "").strip() or "豆瓣条目"
        media_type = "tv" if row.get("type") == "tv" else "movie"
        series, season = _series_and_season(title) if media_type == "tv" else (title, None)
        watched_at = _parse_watched_at(str(row.get("watched_at") or ""), tz, fetched_at)
        drafts.append(
            EventDraft(
                kind=EVENT_KIND,
                external_key=f"douban:{interest_id or subject_id}",
                occurred_at=watched_at,
                local_date=watched_at.astimezone(tz).date(),
                title=title,
                details={
                    "subject_id": subject_id,
                    "media_type": media_type,
                    "series": series,
                    "season": season,
                    "episodes": row.get("episodes"),
                    "duration_minutes": row.get("duration_minutes"),
                    "watch_minutes": (
                        row.get("duration_minutes")
                        if media_type == "movie"
                        else (
                            (row.get("episodes") or 0) * (row.get("duration_minutes") or 0)
                        )
                    ),
                    "year": row.get("year") or "",
                    "rating": row.get("rating"),
                    "subject_rating": row.get("subject_rating"),
                    "tags": row.get("tags") or [],
                    "poster_url": row.get("poster_url") or "",
                    "url": row.get("url") or "",
                    "original_title": row.get("original_title") or "",
                    "comment": row.get("comment") or "",
                    "source": "douban",
                },
            )
        )
    return drafts
