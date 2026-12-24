from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import UTC, datetime
from typing import Any, Self
from zoneinfo import ZoneInfo

import httpx

from app.connectors.base import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorPullResult,
    ConnectorSchemaError,
    ConnectorUserNotFound,
    EventDraft,
    MetricDraft,
    NormalizedDraft,
    RawEnvelope,
)

SOURCE = "leetcode"
SITE = "cn"
CONNECTOR_VERSION = "leetcode-cn/1"

LEETCODE_CN_ORIGIN = "https://leetcode.cn"
GRAPHQL_URL = f"{LEETCODE_CN_ORIGIN}/graphql/"
NOJ_GO_GRAPHQL_URL = f"{LEETCODE_CN_ORIGIN}/graphql/noj-go/"

DEFAULT_HEADERS = {
    "Accept": "application/json",
    "Content-Type": "application/json",
    "Origin": LEETCODE_CN_ORIGIN,
    "Referer": f"{LEETCODE_CN_ORIGIN}/",
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36 negentropy-log/0.1"
    ),
}

PROFILE_QUERY = """
query userProfile($userSlug: String!) {
  userProfilePublicProfile(userSlug: $userSlug) {
    username
  }
  userProfileUserQuestionProgress(userSlug: $userSlug) {
    numAcceptedQuestions { difficulty count }
    numFailedQuestions { difficulty count }
    numUntouchedQuestions { difficulty count }
  }
  userProfileUserQuestionSubmitStats(userSlug: $userSlug) {
    acSubmissionNum { difficulty count }
    totalSubmissionNum { difficulty count }
  }
}
"""

CALENDAR_QUERY = """
query userProfileCalendar($userSlug: String!, $year: Int) {
  userCalendar(userSlug: $userSlug, year: $year) {
    streak
    totalActiveDays
    submissionCalendar
    activeYears
  }
}
"""

RECENT_AC_QUERY = """
query recentAcSubmissions($userSlug: String!) {
  recentACSubmissions(userSlug: $userSlug) {
    submissionId
    submitTime
    question {
      title
      translatedTitle
      titleSlug
      questionFrontendId
    }
  }
}
"""

USER_STATUS_QUERY = """
query globalData {
  userStatus { userSlug isSignedIn username }
}
"""

SOLVED_QUESTIONS_QUERY = """
query userProgressQuestionList($filters: UserProgressQuestionListInput) {
  userProgressQuestionList(filters: $filters) {
    totalNum
    questions {
      frontendId
      title
      translatedTitle
      titleSlug
      difficulty
      lastSubmittedAt
      numSubmitted
      questionStatus
      lastResult
    }
  }
}
"""

SUBMISSION_LIST_QUERY = """
query submissionList($offset: Int!, $limit: Int!) {
  submissionList(offset: $offset, limit: $limit) {
    submissions {
      id
      title
      timestamp
      statusDisplay
      lang
    }
    hasNext
  }
}
"""

RETRYABLE_STATUSES = {429, 500, 502, 503, 504}

logger = logging.getLogger(__name__)



class LeetCodeCNClient:
    """Small synchronous client for the public LeetCode CN GraphQL endpoints."""

    def __init__(
        self,
        username: str,
        *,
        session: str | None = None,
        csrf_token: str | None = None,
        timeout: float = 15.0,
        max_retries: int = 2,
        http_client: httpx.Client | None = None,
    ) -> None:
        username = username.strip()
        if not username:
            raise ValueError("username must not be empty")
        self.username = username
        self._session_cookie = session.strip() if session else None
        self._csrf_token = csrf_token.strip() if csrf_token else None
        if bool(self._session_cookie) != bool(self._csrf_token):
            raise ConnectorError(
                "Both LEETCODE_CN_SESSION and LEETCODE_CN_CSRF_TOKEN are required"
            )
        self.max_retries = max_retries
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            timeout=timeout,
            headers=DEFAULT_HEADERS,
            trust_env=False,
        )

    @property
    def has_auth(self) -> bool:
        return bool(self._session_cookie and self._csrf_token)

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

    def _post_graphql(
        self,
        url: str,
        operation_name: str,
        query: str,
        variables: dict[str, Any],
        *,
        auth: bool = False,
    ) -> dict[str, Any]:
        body = {
            "operationName": operation_name,
            "query": query,
            "variables": variables,
        }
        request_headers: dict[str, str] | None = None
        if auth:
            if not self.has_auth:
                raise ConnectorError(
                    "LeetCode CN login state is not configured"
                )
            request_headers = {
                "x-csrftoken": self._csrf_token or "",
                "Cookie": (
                    f"LEETCODE_SESSION={self._session_cookie or ''}; "
                    f"csrftoken={self._csrf_token or ''}"
                ),
            }
        attempts = self.max_retries + 1

        for attempt in range(attempts):
            response: httpx.Response | None = None
            try:
                response = self._client.post(
                    url,
                    json=body,
                    headers=request_headers,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt + 1 >= attempts:
                    raise ConnectorError(
                        f"LeetCode CN request failed for {operation_name}: {exc}"
                    ) from exc
                time.sleep(self._retry_delay(attempt))
                continue

            if response.status_code in RETRYABLE_STATUSES:
                if attempt + 1 >= attempts:
                    raise ConnectorError(
                        f"LeetCode CN returned HTTP {response.status_code} "
                        f"for {operation_name}"
                    )
                time.sleep(self._retry_delay(attempt, response))
                continue

            if response.status_code in {401, 403} and auth:
                raise ConnectorAuthError(
                    "LeetCode CN login state is invalid or expired; "
                    "update LEETCODE_CN_SESSION / LEETCODE_CN_CSRF_TOKEN"
                )

            if response.status_code >= 400:
                snippet = response.text[:300].replace("\n", " ")
                raise ConnectorError(
                    f"LeetCode CN returned HTTP {response.status_code} "
                    f"for {operation_name}: {snippet}"
                )

            try:
                payload = response.json()
            except ValueError as exc:
                raise ConnectorSchemaError(
                    f"LeetCode CN returned invalid JSON for {operation_name}"
                ) from exc

            if not isinstance(payload, dict):
                raise ConnectorSchemaError(
                    f"LeetCode CN returned an unexpected payload for {operation_name}"
                )

            errors = payload.get("errors")
            if errors:
                messages = []
                if isinstance(errors, list):
                    for item in errors:
                        if isinstance(item, dict):
                            message = item.get("message")
                            if message:
                                messages.append(str(message))
                detail = "; ".join(messages) or str(errors)
                raise ConnectorError(
                    f"LeetCode CN GraphQL error for {operation_name}: {detail}"
                )

            data = payload.get("data")
            if not isinstance(data, dict):
                raise ConnectorSchemaError(
                    f"LeetCode CN returned no data for {operation_name}"
                )
            return data

        raise ConnectorError(f"LeetCode CN request failed for {operation_name}")

    def fetch_profile(self) -> dict[str, Any]:
        data = self._post_graphql(
            GRAPHQL_URL,
            "userProfile",
            PROFILE_QUERY,
            {"userSlug": self.username},
        )
        if data.get("userProfilePublicProfile") is None:
            raise ConnectorUserNotFound(
                f"LeetCode CN user not found: {self.username}"
            )
        return data

    def fetch_calendar(self, year: int) -> dict[str, Any]:
        data = self._post_graphql(
            NOJ_GO_GRAPHQL_URL,
            "userProfileCalendar",
            CALENDAR_QUERY,
            {"userSlug": self.username, "year": year},
        )
        calendar = data.get("userCalendar")
        if not isinstance(calendar, dict):
            raise ConnectorError(
                f"LeetCode CN calendar is unavailable for {self.username} ({year})"
            )
        return data

    def fetch_recent_accepted(self) -> dict[str, Any]:
        return self._post_graphql(
            NOJ_GO_GRAPHQL_URL,
            "recentAcSubmissions",
            RECENT_AC_QUERY,
            {"userSlug": self.username},
        )

    def fetch_user_status(self) -> dict[str, Any]:
        data = self._post_graphql(
            GRAPHQL_URL,
            "globalData",
            USER_STATUS_QUERY,
            {},
            auth=True,
        )
        status = data.get("userStatus")
        if not isinstance(status, dict) or not status.get("isSignedIn"):
            raise ConnectorAuthError(
                "LeetCode CN login state is invalid or expired; "
                "update LEETCODE_CN_SESSION / LEETCODE_CN_CSRF_TOKEN"
            )
        signed_in_slug = status.get("userSlug")
        if (
            isinstance(signed_in_slug, str)
            and signed_in_slug.lower() != self.username.lower()
        ):
            raise ConnectorAuthError(
                "LeetCode CN login state belongs to a different user"
            )
        return data

    def fetch_solved_questions(self) -> dict[str, Any]:
        data = self._post_graphql(
            GRAPHQL_URL,
            "userProgressQuestionList",
            SOLVED_QUESTIONS_QUERY,
            {
                "filters": {
                    "questionStatus": "SOLVED",
                    "skip": 0,
                    "limit": 4000,
                }
            },
            auth=True,
        )
        progress = data.get("userProgressQuestionList")
        if not isinstance(progress, dict):
            raise ConnectorError(
                "LeetCode CN solved-question progress is unavailable; "
                "check the account's Recent AC Problems and Submission Details setting"
            )
        questions = progress.get("questions")
        if not isinstance(questions, list):
            raise ConnectorSchemaError(
                "LeetCode CN solved questions must be a list"
            )
        return data

    def fetch_submission_history(
        self,
        *,
        since_timestamp: int | None = None,
    ) -> list[dict[str, Any]]:
        submissions: list[dict[str, Any]] = []
        offset = 0
        page_size = 40
        for _ in range(200):
            data = self._post_graphql(
                GRAPHQL_URL,
                "submissionList",
                SUBMISSION_LIST_QUERY,
                {"offset": offset, "limit": page_size},
                auth=True,
            )
            page = data.get("submissionList")
            if not isinstance(page, dict):
                raise ConnectorSchemaError(
                    "LeetCode CN submission list is unavailable"
                )
            rows = page.get("submissions")
            if not isinstance(rows, list):
                raise ConnectorSchemaError(
                    "LeetCode CN submission rows must be a list"
                )
            if not rows:
                break
            submissions.extend(rows)

            if since_timestamp is not None:
                timestamps = [
                    int(row["timestamp"])
                    for row in rows
                    if isinstance(row, dict) and row.get("timestamp")
                ]
                if timestamps and min(timestamps) < since_timestamp:
                    break

            if not page.get("hasNext"):
                break
            offset += max(1, len(rows))

        if since_timestamp is not None:
            submissions = [
                row
                for row in submissions
                if isinstance(row, dict)
                and int(row.get("timestamp") or 0) >= since_timestamp
            ]
        return submissions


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


def _as_intish(value: Any, label: str) -> int:
    if isinstance(value, bool):
        raise ConnectorSchemaError(f"Expected integer at {label}, got {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            pass
    raise ConnectorSchemaError(f"Expected integer at {label}, got {value!r}")


def _require_dict(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConnectorSchemaError(f"Expected object at {label}")
    return value


def _difficulty_counts(value: Any, label: str) -> dict[str, int]:
    if not isinstance(value, list):
        raise ConnectorSchemaError(f"Expected list at {label}")
    counts: dict[str, int] = {}
    for item in value:
        item = _require_dict(item, f"{label}[]")
        difficulty = item.get("difficulty")
        if not isinstance(difficulty, str):
            raise ConnectorSchemaError(f"Expected difficulty string at {label}")
        count = _as_int(item.get("count"), f"{label}.{difficulty}.count")
        key = difficulty.upper()
        counts[key] = counts.get(key, 0) + count
    return counts


def _calendar_dates(
    raw_calendar: Any, tz: ZoneInfo
) -> dict[Any, int]:
    if not isinstance(raw_calendar, str):
        raise ConnectorSchemaError("Expected submissionCalendar to be a JSON string")
    try:
        parsed = json.loads(raw_calendar)
    except ValueError as exc:
        raise ConnectorSchemaError("submissionCalendar is not valid JSON") from exc
    if not isinstance(parsed, dict):
        raise ConnectorSchemaError("submissionCalendar must decode to an object")

    counts: dict[Any, int] = {}
    for timestamp_raw, count_raw in parsed.items():
        try:
            timestamp = int(timestamp_raw)
        except (TypeError, ValueError) as exc:
            raise ConnectorSchemaError(
                f"Invalid submissionCalendar timestamp: {timestamp_raw!r}"
            ) from exc
        count = _as_int(count_raw, f"submissionCalendar[{timestamp_raw}]")
        occurred = datetime.fromtimestamp(timestamp, tz=UTC)
        local_date = occurred.astimezone(tz).date()
        counts[local_date] = counts.get(local_date, 0) + count
    return counts


def normalize_leetcode_cn(
    payload: dict[str, Any],
    *,
    fetched_at: datetime,
    tz: ZoneInfo,
) -> list[NormalizedDraft]:
    """Turn a stored LeetCode CN raw envelope into metric / event drafts."""

    if fetched_at.tzinfo is None:
        raise ConnectorSchemaError("fetched_at must be timezone-aware")

    operation = payload.get("operation")
    data = _require_dict(payload.get("data"), "data")
    fetched_date = fetched_at.astimezone(tz).date()

    if operation == "problem_history":
        progress = _require_dict(
            data.get("solved_questions"),
            "problem_history.solved_questions",
        )
        progress_node = _require_dict(
            progress.get("userProgressQuestionList"),
            "userProgressQuestionList",
        )
        questions = progress_node.get("questions")
        if not isinstance(questions, list):
            raise ConnectorSchemaError(
                "LeetCode CN solved questions must be a list"
            )
        metadata: dict[str, dict[str, Any]] = {}
        for raw_question in questions:
            question = _require_dict(raw_question, "questions[]")
            for key in ("title", "translatedTitle"):
                value = question.get(key)
                if isinstance(value, str) and value:
                    metadata[value] = question

        submissions = data.get("submissions")
        if not isinstance(submissions, list):
            raise ConnectorSchemaError(
                "LeetCode CN problem history submissions must be a list"
            )

        drafts: list[NormalizedDraft] = []
        for raw_submission in submissions:
            submission = _require_dict(raw_submission, "submissions[]")
            if str(submission.get("statusDisplay", "")).lower() != "accepted":
                continue
            submission_id = _as_intish(
                submission.get("id"),
                "submissions[].id",
            )
            submit_time = _as_intish(
                submission.get("timestamp"),
                "submissions[].timestamp",
            )
            raw_title = submission.get("title")
            meta = metadata.get(raw_title) if isinstance(raw_title, str) else None
            meta = meta or {}
            difficulty = meta.get("difficulty")
            if isinstance(difficulty, str):
                difficulty = difficulty.upper()
            else:
                difficulty = None
            translated_title = meta.get("translatedTitle") or raw_title
            english_title = meta.get("title")
            display_title = translated_title or english_title or "Unknown"
            occurred_at = datetime.fromtimestamp(submit_time, tz=UTC)
            drafts.append(
                EventDraft(
                    kind="leetcode.accepted_submission",
                    external_key=str(submission_id),
                    occurred_at=occurred_at,
                    local_date=occurred_at.astimezone(tz).date(),
                    title=display_title,
                    details={
                        "title": english_title,
                        "translated_title": translated_title,
                        "title_slug": meta.get("titleSlug"),
                        "question_frontend_id": meta.get("frontendId"),
                        "difficulty": difficulty,
                        "submit_time": submit_time,
                        "lang": submission.get("lang"),
                    },
                )
            )
        return drafts

    if operation == "profile":
        if data.get("userProfilePublicProfile") is None:
            raise ConnectorUserNotFound("LeetCode CN profile is unavailable")
        progress = _require_dict(
            data.get("userProfileUserQuestionProgress"),
            "userProfileUserQuestionProgress",
        )
        submit_stats = _require_dict(
            data.get("userProfileUserQuestionSubmitStats"),
            "userProfileUserQuestionSubmitStats",
        )

        solved = _difficulty_counts(
            progress.get("numAcceptedQuestions"),
            "numAcceptedQuestions",
        )
        failed = _difficulty_counts(
            progress.get("numFailedQuestions"),
            "numFailedQuestions",
        )
        untouched = _difficulty_counts(
            progress.get("numUntouchedQuestions"),
            "numUntouchedQuestions",
        )
        accepted = _difficulty_counts(
            submit_stats.get("acSubmissionNum"),
            "acSubmissionNum",
        )
        total = _difficulty_counts(
            submit_stats.get("totalSubmissionNum"),
            "totalSubmissionNum",
        )

        difficulties = sorted(set(solved) | set(failed) | set(untouched) | set(accepted) | set(total))
        by_difficulty = {
            difficulty: {
                "solved": solved.get(difficulty, 0),
                "failed": failed.get(difficulty, 0),
                "untouched": untouched.get(difficulty, 0),
                "accepted_submissions": accepted.get(difficulty, 0),
                "total_submissions": total.get(difficulty, 0),
            }
            for difficulty in difficulties
        }
        details = {"by_difficulty": by_difficulty, "source": "leetcode.cn"}

        return [
            MetricDraft(
                metric="leetcode.solved_total",
                local_date=fetched_date,
                value=float(sum(solved.values())),
                details=details,
            ),
            MetricDraft(
                metric="leetcode.accepted_submissions_total",
                local_date=fetched_date,
                value=float(sum(accepted.values())),
                details=details,
            ),
            MetricDraft(
                metric="leetcode.total_submissions_total",
                local_date=fetched_date,
                value=float(sum(total.values())),
                details=details,
            ),
        ]

    if operation == "calendar":
        calendar = _require_dict(data.get("userCalendar"), "userCalendar")
        year = payload.get("year")
        if year is not None:
            year = _as_int(year, "year")
        counts = _calendar_dates(calendar.get("submissionCalendar"), tz)
        drafts: list[NormalizedDraft] = [
            MetricDraft(
                metric="leetcode.daily_submissions",
                local_date=local_date,
                value=float(count),
                details={"year": year} if year is not None else {},
            )
            for local_date, count in sorted(counts.items())
        ]

        if payload.get("scope") == "current":
            streak = calendar.get("streak")
            if isinstance(streak, bool) or not isinstance(streak, int):
                raise ConnectorSchemaError("Expected integer at userCalendar.streak")
            total_active_days = calendar.get("totalActiveDays")
            if isinstance(total_active_days, bool) or not isinstance(total_active_days, int):
                total_active_days = None
            drafts.append(
                MetricDraft(
                    metric="leetcode.current_streak",
                    local_date=fetched_date,
                    value=float(streak),
                    details={
                        "year": year,
                        "total_active_days": total_active_days,
                    },
                )
            )
        return drafts

    if operation == "recent_ac":
        submissions = data.get("recentACSubmissions") or []
        if not isinstance(submissions, list):
            raise ConnectorSchemaError("recentACSubmissions must be a list")

        drafts = []
        for item in submissions:
            item = _require_dict(item, "recentACSubmissions[]")
            submission_id = _as_int(
                item.get("submissionId"), "recentACSubmissions[].submissionId"
            )
            submit_time = _as_int(
                item.get("submitTime"), "recentACSubmissions[].submitTime"
            )
            question = _require_dict(
                item.get("question"), "recentACSubmissions[].question"
            )
            occurred_at = datetime.fromtimestamp(submit_time, tz=UTC)
            title = question.get("translatedTitle") or question.get("title")
            if title is not None and not isinstance(title, str):
                title = str(title)
            drafts.append(
                EventDraft(
                    kind="leetcode.accepted_submission",
                    external_key=str(submission_id),
                    occurred_at=occurred_at,
                    local_date=occurred_at.astimezone(tz).date(),
                    title=title,
                    details={
                        "title": question.get("title"),
                        "translated_title": question.get("translatedTitle"),
                        "title_slug": question.get("titleSlug"),
                        "question_frontend_id": question.get("questionFrontendId"),
                        "submit_time": submit_time,
                    },
                )
            )
        return drafts

    raise ConnectorSchemaError(f"Unknown LeetCode CN operation: {operation!r}")


class LeetCodeCNConnector:
    """Collects the public LeetCode CN stats and submission calendar."""

    source = SOURCE
    site = SITE
    connector_version = CONNECTOR_VERSION

    def __init__(
        self,
        username: str,
        *,
        session: str | None = None,
        csrf_token: str | None = None,
        timezone: str = "Asia/Shanghai",
        timeout: float = 15.0,
        max_retries: int = 2,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.username = username.strip()
        self.tz = ZoneInfo(timezone)
        self._client = LeetCodeCNClient(
            self.username,
            session=session,
            csrf_token=csrf_token,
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

    def _envelope(
        self,
        operation: str,
        data: dict[str, Any],
        fetched_at: datetime,
        *,
        year: int | None = None,
        scope: str | None = None,
    ) -> RawEnvelope:
        local_date = fetched_at.astimezone(self.tz).date().isoformat()
        year_part = "" if year is None else f":{year}"
        scope_part = "" if scope is None else f":{scope}"
        key = (
            f"{operation}{scope_part}{year_part}:{local_date}:"
            f"{_response_hash(data)}"
        )
        payload: dict[str, Any] = {
            "operation": operation,
            "data": data,
        }
        if year is not None:
            payload["year"] = year
        if scope is not None:
            payload["scope"] = scope
        return RawEnvelope(
            external_key=key,
            fetched_at=fetched_at,
            payload=payload,
            connector_version=CONNECTOR_VERSION,
        )

    def pull(
        self,
        *,
        all_years: bool = False,
        fetched_at: datetime | None = None,
    ) -> ConnectorPullResult:
        fetched_at = fetched_at or datetime.now(UTC)
        if fetched_at.tzinfo is None:
            raise ValueError("fetched_at must be timezone-aware")

        envelopes: list[RawEnvelope] = []
        profile = self._client.fetch_profile()
        envelopes.append(
            self._envelope("profile", profile, fetched_at)
        )

        current_year = fetched_at.astimezone(self.tz).year
        calendar = self._client.fetch_calendar(current_year)
        envelopes.append(
            self._envelope(
                "calendar",
                calendar,
                fetched_at,
                year=current_year,
                scope="current",
            )
        )

        calendar_node = _require_dict(
            calendar.get("userCalendar"), "userCalendar"
        )
        active_years_raw = calendar_node.get("activeYears") or []
        if not isinstance(active_years_raw, list):
            raise ConnectorSchemaError("activeYears must be a list")
        active_years = sorted(
            {
                _as_int(year, "activeYears[]")
                for year in active_years_raw
            }
        )

        if all_years:
            for year in active_years:
                if year == current_year:
                    continue
                past_calendar = self._client.fetch_calendar(year)
                envelopes.append(
                    self._envelope(
                        "calendar",
                        past_calendar,
                        fetched_at,
                        year=year,
                        scope="year",
                    )
                )

        recent = self._client.fetch_recent_accepted()
        envelopes.append(
            self._envelope("recent_ac", recent, fetched_at)
        )

        meta: dict[str, Any] = {
            "active_years": active_years,
            "auth_status": "not_configured",
        }
        if self._client.has_auth:
            try:
                self._client.fetch_user_status()
                solved_questions = self._client.fetch_solved_questions()
                since_timestamp = (
                    None
                    if all_years
                    else int(
                        datetime(
                            current_year,
                            1,
                            1,
                            tzinfo=self.tz,
                        ).timestamp()
                    )
                )
                submissions = self._client.fetch_submission_history(
                    since_timestamp=since_timestamp,
                )
                history_data = {
                    "solved_questions": solved_questions,
                    "submissions": submissions,
                }
                envelopes.append(
                    self._envelope(
                        "problem_history",
                        history_data,
                        fetched_at,
                        scope="all" if all_years else "current",
                    )
                )
                meta["auth_status"] = "ok"
            except ConnectorAuthError as exc:
                # Keep the public daily calendar/profile, but don't let a
                # low-detail recent-AC snapshot overwrite richer stored events.
                envelopes = [
                    envelope
                    for envelope in envelopes
                    if envelope.payload.get("operation") != "recent_ac"
                ]
                meta["auth_status"] = "expired"
                meta["auth_error"] = str(exc)
                logger.warning(
                    "LeetCode CN auth history skipped (token expired): %s",
                    exc,
                )

        return ConnectorPullResult(envelopes=envelopes, meta=meta)
