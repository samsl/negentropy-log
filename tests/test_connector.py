from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from app.connectors.base import ConnectorError, ConnectorUserNotFound
from app.connectors.leetcode_cn import LeetCodeCNConnector, normalize_leetcode_cn
from tests.helpers import FETCHED_AT, TZ, load_data


def make_transport(requests: list[tuple[str, str, Any]]):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        operation = body["operationName"]
        variables = body.get("variables", {})
        requests.append((request.url.path, operation, variables.get("year")))

        if operation == "userProfile":
            return httpx.Response(
                200, json={"data": load_data("leetcode_profile.json")}
            )
        if operation == "userProfileCalendar":
            year = variables.get("year")
            fixture = (
                "leetcode_calendar_2026.json"
                if year == 2026
                else "leetcode_calendar_2025.json"
            )
            return httpx.Response(200, json={"data": load_data(fixture)})
        if operation == "recentAcSubmissions":
            return httpx.Response(
                200, json={"data": load_data("leetcode_recent_ac.json")}
            )
        raise AssertionError(f"Unexpected operation: {operation}")

    return httpx.MockTransport(handler)


def test_pull_uses_expected_endpoints_and_backfills_years() -> None:
    requests: list[tuple[str, str, Any]] = []
    transport = make_transport(requests)
    with httpx.Client(transport=transport) as http_client, LeetCodeCNConnector(
        "alice",
        timezone="Asia/Shanghai",
        http_client=http_client,
    ) as connector:
        result = connector.pull(all_years=True, fetched_at=FETCHED_AT)

    assert requests == [
        ("/graphql/", "userProfile", None),
        ("/graphql/noj-go/", "userProfileCalendar", 2026),
        ("/graphql/noj-go/", "userProfileCalendar", 2025),
        ("/graphql/noj-go/", "recentAcSubmissions", None),
    ]
    assert result.meta["active_years"] == [2025, 2026]
    assert [envelope.payload["operation"] for envelope in result.envelopes] == [
        "profile",
        "calendar",
        "calendar",
        "recent_ac",
    ]
    assert result.envelopes[1].payload["scope"] == "current"
    assert result.envelopes[2].payload["scope"] == "year"
    assert result.envelopes[2].payload["year"] == 2025


def test_pull_current_year_only_by_default() -> None:
    requests: list[tuple[str, str, Any]] = []
    transport = make_transport(requests)
    with httpx.Client(transport=transport) as http_client, LeetCodeCNConnector(
        "alice",
        timezone="Asia/Shanghai",
        http_client=http_client,
    ) as connector:
        result = connector.pull(fetched_at=FETCHED_AT)

    assert requests == [
        ("/graphql/", "userProfile", None),
        ("/graphql/noj-go/", "userProfileCalendar", 2026),
        ("/graphql/noj-go/", "recentAcSubmissions", None),
    ]
    assert len(result.envelopes) == 3


def test_unknown_user_raises_before_calendar_fetch() -> None:
    requests: list[tuple[str, str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(
            (
                request.url.path,
                body["operationName"],
                body.get("variables", {}).get("year"),
            )
        )
        data = load_data("leetcode_profile.json")
        data["userProfilePublicProfile"] = None
        return httpx.Response(200, json={"data": data})

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as http_client,
        LeetCodeCNConnector(
            "missing-user",
            timezone="Asia/Shanghai",
            http_client=http_client,
        ) as connector,
        pytest.raises(ConnectorUserNotFound),
    ):
        connector.pull(fetched_at=FETCHED_AT)

    assert requests == [("/graphql/", "userProfile", None)]


def test_graphql_errors_are_raised() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"errors": [{"message": "boom"}]})

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as http_client,
        LeetCodeCNConnector(
            "alice",
            timezone="Asia/Shanghai",
            http_client=http_client,
        ) as connector,
        pytest.raises(ConnectorError, match="boom"),
    ):
        connector.pull(fetched_at=FETCHED_AT)


def test_authenticated_history_pull_enriches_events() -> None:
    requests: list[tuple[str, str, int | None, bool]] = []
    solved_questions = {
        "userProgressQuestionList": {
            "totalNum": 2,
            "questions": [
                {
                    "frontendId": "1",
                    "title": "Two Sum",
                    "translatedTitle": "两数之和",
                    "titleSlug": "two-sum",
                    "difficulty": "EASY",
                    "lastSubmittedAt": "2026-12-19T00:00:00+00:00",
                    "numSubmitted": 1,
                    "questionStatus": "SOLVED",
                    "lastResult": "AC",
                },
                {
                    "frontendId": "15",
                    "title": "3Sum",
                    "translatedTitle": "三数之和",
                    "titleSlug": "3sum",
                    "difficulty": "MEDIUM",
                    "lastSubmittedAt": "2026-12-18T00:00:00+00:00",
                    "numSubmitted": 1,
                    "questionStatus": "SOLVED",
                    "lastResult": "AC",
                },
            ],
        }
    }
    recent_ts = int(datetime(2026, 12, 19, 0, 0, tzinfo=UTC).timestamp())
    older_ts = int(datetime(2025, 12, 31, 0, 0, tzinfo=UTC).timestamp())

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        operation = body["operationName"]
        variables = body.get("variables", {})
        auth_request = operation in {
            "globalData",
            "userProgressQuestionList",
            "submissionList",
        }
        requests.append(
            (
                request.url.path,
                operation,
                variables.get("offset"),
                auth_request,
            )
        )
        if auth_request:
            assert request.headers.get("x-csrftoken") == "test-csrf"
            cookie_header = request.headers.get("cookie", "")
            assert "LEETCODE_SESSION=test-session" in cookie_header
            assert "csrftoken=test-csrf" in cookie_header

        if operation == "userProfile":
            return httpx.Response(
                200, json={"data": load_data("leetcode_profile.json")}
            )
        if operation == "userProfileCalendar":
            return httpx.Response(
                200,
                json={"data": load_data("leetcode_calendar_2026.json")},
            )
        if operation == "recentAcSubmissions":
            return httpx.Response(
                200, json={"data": load_data("leetcode_recent_ac.json")}
            )
        if operation == "globalData":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "userStatus": {
                            "userSlug": "alice",
                            "isSignedIn": True,
                            "username": "alice",
                        }
                    }
                },
            )
        if operation == "userProgressQuestionList":
            return httpx.Response(200, json={"data": solved_questions})
        if operation == "submissionList":
            if variables["offset"] == 0:
                rows = [
                    {
                        "id": "101",
                        "title": "两数之和",
                        "timestamp": str(recent_ts),
                        "statusDisplay": "Accepted",
                        "lang": "python3",
                    },
                    {
                        "id": "102",
                        "title": "三数之和",
                        "timestamp": str(recent_ts - 86400),
                        "statusDisplay": "Wrong Answer",
                        "lang": "python3",
                    },
                    {
                        "id": "103",
                        "title": "Two Sum",
                        "timestamp": str(recent_ts - 172800),
                        "statusDisplay": "Accepted",
                        "lang": "python3",
                    },
                ]
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "submissionList": {
                                "submissions": rows,
                                "hasNext": True,
                            }
                        }
                    },
                )
            return httpx.Response(
                200,
                json={
                    "data": {
                        "submissionList": {
                            "submissions": [
                                {
                                    "id": "104",
                                    "title": "旧题",
                                    "timestamp": str(older_ts),
                                    "statusDisplay": "Accepted",
                                    "lang": "python3",
                                }
                            ],
                            "hasNext": False,
                        }
                    }
                },
            )
        raise AssertionError(f"Unexpected operation: {operation}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client, (
        LeetCodeCNConnector(
            "alice",
            session="test-session",
            csrf_token="test-csrf",
            timezone="Asia/Shanghai",
            http_client=http_client,
        )
    ) as connector:
        result = connector.pull(fetched_at=FETCHED_AT)

    assert [envelope.payload["operation"] for envelope in result.envelopes] == [
        "profile",
        "calendar",
        "recent_ac",
        "problem_history",
    ]
    history = result.envelopes[-1]
    assert history.payload["scope"] == "current"
    assert len(history.payload["data"]["submissions"]) == 3
    assert [
        (operation, offset)
        for _path, operation, offset, _auth in requests
        if operation == "submissionList"
    ] == [("submissionList", 0), ("submissionList", 3)]

    drafts = normalize_leetcode_cn(
        history.payload,
        fetched_at=FETCHED_AT,
        tz=TZ,
    )
    events = {draft.external_key: draft for draft in drafts}
    # Only accepted submissions become events; the failed row is skipped.
    assert sorted(events) == ["101", "103"]
    assert events["101"].details["difficulty"] == "EASY"
    assert events["101"].details["translated_title"] == "两数之和"
    assert events["103"].details["difficulty"] == "EASY"
    assert events["103"].title == "两数之和"


def test_expired_leetcode_login_falls_back_to_public_data() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        operation = body["operationName"]
        if operation == "userProfile":
            return httpx.Response(
                200, json={"data": load_data("leetcode_profile.json")}
            )
        if operation == "userProfileCalendar":
            return httpx.Response(
                200,
                json={"data": load_data("leetcode_calendar_2026.json")},
            )
        if operation == "recentAcSubmissions":
            return httpx.Response(
                200, json={"data": load_data("leetcode_recent_ac.json")}
            )
        if operation == "globalData":
            return httpx.Response(401)
        raise AssertionError(f"Unexpected operation: {operation}")

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as http_client,
        LeetCodeCNConnector(
            "alice",
            session="expired-session",
            csrf_token="expired-csrf",
            timezone="Asia/Shanghai",
            http_client=http_client,
        ) as connector,
    ):
        result = connector.pull(fetched_at=FETCHED_AT)

    assert [env.payload["operation"] for env in result.envelopes] == [
        "profile",
        "calendar",
    ]
    assert result.meta["active_years"] == [2025, 2026]
    assert result.meta["auth_status"] == "expired"
    assert "login state" in result.meta["auth_error"]
