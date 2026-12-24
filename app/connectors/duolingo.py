from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import UTC, date, datetime
from typing import Any, Self
from zoneinfo import ZoneInfo

import httpx

from app.connectors.base import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorPullResult,
    ConnectorSchemaError,
    ConnectorUserNotFound,
    MetricDraft,
    NormalizedDraft,
    RawEnvelope,
)

SOURCE = "duolingo"
SITE = ""
CONNECTOR_VERSION = "duolingo/1"

logger = logging.getLogger(__name__)

DUOLINGO_USERS_URL = "https://www.duolingo.com/2017-06-30/users"
DUOLINGO_HISTORY_START_DATE = date(1970, 1, 1)
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}

DEFAULT_HEADERS = {
    "Accept": "application/json",
    "Referer": "https://www.duolingo.com/",
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36 negentropy-log/0.1"
    ),
}


class DuolingoClient:
    """Duolingo public profile + optional authenticated history client.

    The public endpoint returns current total XP, streak and course data. When a
    browser JWT is configured, xp_summaries supplies authoritative daily XP and
    session history. The token is never included in raw payloads or errors.
    """

    def __init__(
        self,
        username: str,
        *,
        jwt: str | None = None,
        timeout: float = 15.0,
        max_retries: int = 2,
        http_client: httpx.Client | None = None,
    ) -> None:
        username = username.strip()
        if not username:
            raise ValueError("username must not be empty")
        self.username = username
        self.jwt = jwt.strip() if jwt else None
        self.max_retries = max_retries
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            timeout=timeout,
            headers=DEFAULT_HEADERS,
            trust_env=False,
        )

    @property
    def has_jwt(self) -> bool:
        return bool(self.jwt)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    @staticmethod
    def _retry_delay(attempt: int, response: httpx.Response | None = None) -> float:
        if response is not None:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                try:
                    return min(max(float(retry_after), 0.0), 30.0)
                except ValueError:
                    pass
        return min(0.5 * (2**attempt), 5.0)

    def _get_json(
        self,
        url: str,
        *,
        params: dict[str, Any],
        operation: str,
        headers: dict[str, str] | None = None,
        auth: bool = False,
    ) -> dict[str, Any]:
        attempts = self.max_retries + 1

        for attempt in range(attempts):
            response: httpx.Response | None = None
            try:
                response = self._client.get(url, params=params, headers=headers)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt + 1 >= attempts:
                    raise ConnectorError(
                        f"Duolingo request failed for {operation}: {exc}"
                    ) from exc
                time.sleep(self._retry_delay(attempt))
                continue

            if response.status_code in {401, 403}:
                if auth:
                    raise ConnectorAuthError(
                        f"Duolingo {operation} unauthorized: "
                        "JWT is invalid or expired; update DUOLINGO_JWT"
                    )
                raise ConnectorError(
                    f"Duolingo {operation} returned HTTP {response.status_code}"
                )

            if response.status_code in RETRYABLE_STATUSES:
                if attempt + 1 >= attempts:
                    raise ConnectorError(
                        f"Duolingo returned HTTP {response.status_code} "
                        f"for {operation}"
                    )
                time.sleep(self._retry_delay(attempt, response))
                continue

            if response.status_code >= 400:
                snippet = response.text[:300].replace("\n", " ")
                raise ConnectorError(
                    f"Duolingo returned HTTP {response.status_code}: {snippet}"
                )

            try:
                payload = response.json()
            except ValueError as exc:
                raise ConnectorSchemaError(
                    "Duolingo returned invalid JSON"
                ) from exc

            if not isinstance(payload, dict):
                raise ConnectorSchemaError(
                    "Duolingo returned an unexpected payload"
                )
            return payload

        raise ConnectorError(f"Duolingo request failed for {operation}")

    def fetch_profile(self) -> dict[str, Any]:
        payload = self._get_json(
            DUOLINGO_USERS_URL,
            params={"username": self.username},
            operation="profile",
        )
        users = payload.get("users")
        if not isinstance(users, list):
            raise ConnectorSchemaError(
                "Duolingo payload does not contain a users list"
            )
        if not users:
            raise ConnectorUserNotFound(
                f"Duolingo user not found: {self.username}"
            )
        return payload

    def fetch_xp_summaries(
        self,
        user_id: int,
        *,
        start_date: date,
    ) -> dict[str, Any]:
        if not self.jwt:
            raise ConnectorError("Duolingo JWT is not configured")
        url = f"https://www.duolingo.com/2017-06-30/users/{user_id}/xp_summaries"
        payload = self._get_json(
            url,
            params={"startDate": start_date.isoformat()},
            headers={"Authorization": f"Bearer {self.jwt}"},
            operation="xp_summaries",
            auth=True,
        )
        summaries = payload.get("summaries")
        if not isinstance(summaries, list):
            raise ConnectorSchemaError(
                "Duolingo payload does not contain an xp summaries list"
            )
        return payload


def _response_hash(data: dict[str, Any]) -> str:
    serialised = json.dumps(
        data,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(serialised.encode("utf-8")).hexdigest()[:16]


def _as_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConnectorSchemaError(f"Expected integer at {label}, got {value!r}")
    return value


def _require_dict(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConnectorSchemaError(f"Expected object at {label}")
    return value


def _course_details(raw_courses: Any) -> list[dict[str, Any]]:
    if raw_courses is None:
        return []
    if not isinstance(raw_courses, list):
        raise ConnectorSchemaError("Duolingo courses must be a list")
    courses: list[dict[str, Any]] = []
    for course in raw_courses:
        if not isinstance(course, dict):
            continue
        courses.append(
            {
                "id": course.get("id"),
                "title": course.get("title"),
                "learning_language": course.get("learningLanguage"),
                "from_language": course.get("fromLanguage"),
                "xp": course.get("xp"),
                "crowns": course.get("crowns"),
            }
        )
    return courses


def _summary_date(value: Any) -> date:
    """Parse a Duolingo xp summary date.

    Numeric dates are UTC midnights that represent a platform day; use the UTC
    date component rather than shifting by the app timezone.
    """

    if isinstance(value, bool):
        raise ConnectorSchemaError("Invalid Duolingo summary date")
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(int(value), tz=UTC).date()
    if isinstance(value, str):
        text = value.strip().replace("/", "-")
        try:
            return date.fromisoformat(text[:10])
        except ValueError as exc:
            raise ConnectorSchemaError(
                f"Invalid Duolingo summary date: {value!r}"
            ) from exc
    raise ConnectorSchemaError(f"Invalid Duolingo summary date: {value!r}")


def _optional_int(value: Any, label: str) -> int:
    if value is None:
        return 0
    return _as_int(value, label)


def normalize_duolingo(
    payload: dict[str, Any],
    *,
    fetched_at: datetime,
    tz: ZoneInfo,
) -> list[NormalizedDraft]:
    if fetched_at.tzinfo is None:
        raise ConnectorSchemaError("fetched_at must be timezone-aware")

    operation = payload.get("operation")

    if operation == "xp_summaries":
        data = _require_dict(payload.get("data"), "data")
        summaries = data.get("summaries")
        if not isinstance(summaries, list):
            raise ConnectorSchemaError("Duolingo summaries must be a list")

        drafts: list[NormalizedDraft] = []
        for item in summaries:
            summary = _require_dict(item, "summaries[]")
            gained_xp_raw = summary.get("gainedXp")
            if gained_xp_raw is None:
                gained_xp_raw = summary.get("gained_xp")
            gained_xp = _optional_int(gained_xp_raw, "summaries[].gainedXp")

            session_seconds_raw = summary.get("totalSessionTime")
            if session_seconds_raw is None:
                session_seconds_raw = summary.get("total_session_time")
            session_seconds = _optional_int(
                session_seconds_raw,
                "summaries[].totalSessionTime",
            )
            sessions = _optional_int(
                summary.get("numSessions"),
                "summaries[].numSessions",
            )
            daily_goal = _optional_int(
                summary.get("dailyGoalXp"),
                "summaries[].dailyGoalXp",
            )
            drafts.append(
                MetricDraft(
                    metric="duolingo.xp_daily",
                    local_date=_summary_date(summary.get("date")),
                    value=float(gained_xp),
                    details={
                        "derived": False,
                        "source": "xp_summaries",
                        "num_sessions": sessions,
                        "total_session_seconds": session_seconds,
                        "streak_extended": bool(summary.get("streakExtended")),
                        "frozen": bool(summary.get("frozen")),
                        "daily_goal_xp": daily_goal,
                        "repaired": bool(summary.get("repaired")),
                        "shielded": bool(summary.get("shielded")),
                        "streak_protected": bool(summary.get("streakProtected")),
                        "user_id": summary.get("userId"),
                    },
                )
            )
        return drafts

    if operation != "profile":
        raise ConnectorSchemaError(
            f"Unknown Duolingo operation: {operation!r}"
        )

    data = _require_dict(payload.get("data"), "data")
    users = data.get("users")
    if not isinstance(users, list):
        raise ConnectorSchemaError("Duolingo users must be a list")
    if not users:
        raise ConnectorUserNotFound("Duolingo profile is unavailable")

    user = _require_dict(users[0], "users[0]")
    total_xp = _as_int(user.get("totalXp"), "totalXp")
    streak = _as_int(user.get("streak"), "streak")
    local_date = fetched_at.astimezone(tz).date()

    streak_data = user.get("streakData")
    streak_start_date = None
    streak_end_date = None
    if isinstance(streak_data, dict):
        current_streak = streak_data.get("currentStreak")
        if isinstance(current_streak, dict):
            streak_start_date = current_streak.get("startDate")
            streak_end_date = current_streak.get("endDate")

    total_xp_details: dict[str, Any] = {
        "user_id": user.get("id"),
        "username": user.get("username"),
        "courses": _course_details(user.get("courses")),
        "current_course_id": user.get("currentCourseId"),
        "has_recent_activity_15": user.get("hasRecentActivity15"),
        "snapshot_at": fetched_at.isoformat(),
    }

    return [
        MetricDraft(
            metric="duolingo.total_xp",
            local_date=local_date,
            value=float(total_xp),
            details=total_xp_details,
        ),
        MetricDraft(
            metric="duolingo.current_streak",
            local_date=local_date,
            value=float(streak),
            details={
                "user_id": user.get("id"),
                "username": user.get("username"),
                "streak_start_date": streak_start_date,
                "streak_end_date": streak_end_date,
                "snapshot_at": fetched_at.isoformat(),
            },
        ),
    ]


class DuolingoConnector:
    source = SOURCE
    site = SITE
    connector_version = CONNECTOR_VERSION

    def __init__(
        self,
        username: str,
        *,
        jwt: str | None = None,
        timezone: str = "Asia/Shanghai",
        timeout: float = 15.0,
        max_retries: int = 2,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.username = username.strip()
        self.tz = ZoneInfo(timezone)
        self._client = DuolingoClient(
            self.username,
            jwt=jwt,
            timeout=timeout,
            max_retries=max_retries,
            http_client=http_client,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def pull(
        self,
        *,
        all_years: bool = False,
        fetched_at: datetime | None = None,
    ) -> ConnectorPullResult:
        fetched_at = fetched_at or datetime.now(UTC)
        if fetched_at.tzinfo is None:
            raise ValueError("fetched_at must be timezone-aware")

        data = self._client.fetch_profile()
        local_date = fetched_at.astimezone(self.tz).date().isoformat()
        external_key = (
            f"profile:{local_date}:{_response_hash(data)}"
        )
        envelopes = [
            RawEnvelope(
                external_key=external_key,
                fetched_at=fetched_at,
                payload={
                    "operation": "profile",
                    "data": data,
                },
                connector_version=CONNECTOR_VERSION,
            )
        ]

        meta: dict[str, Any] = {"auth_status": "not_configured"}
        if self._client.has_jwt:
            try:
                users = data.get("users")
                if not isinstance(users, list) or not users:
                    raise ConnectorSchemaError(
                        "Duolingo profile payload does not contain a user"
                    )
                user = _require_dict(users[0], "users[0]")
                user_id = _as_int(user.get("id"), "users[0].id")
                summaries = self._client.fetch_xp_summaries(
                    user_id,
                    start_date=DUOLINGO_HISTORY_START_DATE,
                )
                envelopes.append(
                    RawEnvelope(
                        external_key=(
                            f"xp_summaries:{local_date}:"
                            f"{_response_hash(summaries)}"
                        ),
                        fetched_at=fetched_at,
                        payload={
                            "operation": "xp_summaries",
                            "start_date": DUOLINGO_HISTORY_START_DATE.isoformat(),
                            "data": summaries,
                        },
                        connector_version=CONNECTOR_VERSION,
                    )
                )
                meta["auth_status"] = "ok"
            except ConnectorAuthError as exc:
                meta["auth_status"] = "expired"
                meta["auth_error"] = str(exc)
                logger.warning(
                    "Duolingo JWT history skipped (token expired): %s",
                    exc,
                )

        return ConnectorPullResult(envelopes=envelopes, meta=meta)
