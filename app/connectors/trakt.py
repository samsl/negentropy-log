from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Callable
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

SOURCE = "trakt"
SITE = ""
CONNECTOR_VERSION = "trakt/1"
EVENT_KIND = "trakt.watched"
OPERATION = "trakt_history"
AUTH_BASE = "https://auth.trakt.tv"
API_BASE = "https://api.trakt.tv"
TOKEN_PATH = BASE_DIR / "data" / "trakt" / "token.json"
DEVICE_CODE_URL = f"{AUTH_BASE}/oauth/device/code"
DEVICE_TOKEN_URL = f"{AUTH_BASE}/oauth/device/token"
TOKEN_URL = f"{AUTH_BASE}/oauth/token"
REDIRECT_URI = "urn:ietf:wg:oauth:2.0:oob"
USER_AGENT = "negentropy-log/0.1"
AUTH_TIMEOUT = 20.0


def _load_token(path: Path = TOKEN_PATH) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _save_token(path: Path, token: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(json.dumps(token, ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(temp, 0o600)
    except OSError:
        pass
    os.replace(temp, path)


def _token_with_expiry(data: dict[str, Any], *, now: float | None = None) -> dict[str, Any]:
    token = dict(data)
    created_at = token.get("created_at")
    expires_in = token.get("expires_in")
    if created_at is None or expires_in is None:
        try:
            token["expires_at"] = float(token.get("expires_at") or 0)
        except (TypeError, ValueError):
            token["expires_at"] = 0
        return token
    try:
        created = float(created_at)
        expires = float(expires_in)
    except (TypeError, ValueError):
        token["expires_at"] = 0
        return token
    reference = now if now is not None else time.time()
    # Keep a small safety margin so a long request does not cross expiry.
    token["expires_at"] = max(created, reference) + expires - 120
    return token


def _post_json(
    client: httpx.Client,
    url: str,
    payload: dict[str, Any],
    *,
    auth_client_id: str | None = None,
) -> httpx.Response:
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    }
    if auth_client_id:
        headers["trakt-api-key"] = auth_client_id
        headers["trakt-api-version"] = "2"
    try:
        return client.post(url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise ConnectorError(f"Trakt auth request failed: {exc}") from exc


def request_device_code(
    client_id: str,
    *,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    client_id = client_id.strip()
    if not client_id:
        raise ConnectorAuthError("TRAKT_CLIENT_ID is not configured")
    own = client is None
    http = client or httpx.Client(timeout=AUTH_TIMEOUT, trust_env=False)
    try:
        response = _post_json(
            http,
            DEVICE_CODE_URL,
            {"client_id": client_id},
            auth_client_id=client_id,
        )
        if response.status_code != 200:
            raise ConnectorAuthError(
                f"Trakt device code request returned HTTP {response.status_code}: "
                f"{response.text[:300]}"
            )
        data = response.json()
        if not isinstance(data, dict) or not data.get("device_code"):
            raise ConnectorSchemaError("Trakt device code response is invalid")
        return data
    except httpx.HTTPError as exc:
        raise ConnectorError(f"Trakt device code request failed: {exc}") from exc
    finally:
        if own:
            http.close()


def poll_device_token(
    client_id: str,
    device_code: str,
    *,
    client_secret: str | None = None,
    client: httpx.Client | None = None,
) -> tuple[str, dict[str, Any]]:
    """Return (status, token_or_empty). Status is success/pending/expired/denied/etc."""
    client_id = client_id.strip()
    if not client_id:
        raise ConnectorAuthError("TRAKT_CLIENT_ID is not configured")
    own = client is None
    http = client or httpx.Client(timeout=AUTH_TIMEOUT, trust_env=False)
    payload: dict[str, Any] = {
        "code": device_code,
        "client_id": client_id,
    }
    secret = (client_secret or "").strip()
    if secret:
        payload["client_secret"] = secret
    try:
        response = _post_json(
            http,
            DEVICE_TOKEN_URL,
            payload,
            auth_client_id=client_id,
        )
        if response.status_code == 200:
            data = response.json()
            if not isinstance(data, dict) or not data.get("access_token"):
                raise ConnectorSchemaError("Trakt device token response is invalid")
            return "success", _token_with_expiry(data)
        status = {
            400: "pending",
            404: "invalid",
            409: "already_used",
            410: "expired",
            418: "denied",
            429: "slow_down",
        }.get(response.status_code, "error")
        if status == "error":
            raise ConnectorAuthError(
                f"Trakt device token poll returned HTTP {response.status_code}: "
                f"{response.text[:300]}"
            )
        return status, {}
    except httpx.HTTPError as exc:
        raise ConnectorError(f"Trakt device token poll failed: {exc}") from exc
    finally:
        if own:
            http.close()


def authorize_device(
    client_id: str,
    *,
    client_secret: str | None = None,
    token_path: str | Path = TOKEN_PATH,
    sleep: Callable[[float], None] = time.sleep,
    on_code: Callable[[dict[str, Any]], None] | None = None,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Run Trakt's OAuth device flow and persist the resulting token."""
    client_id = client_id.strip()
    if not client_id:
        raise ConnectorAuthError("TRAKT_CLIENT_ID is not configured")
    own = client is None
    http = client or httpx.Client(timeout=AUTH_TIMEOUT, trust_env=False)
    try:
        code_data = request_device_code(client_id, client=http)
        if on_code is not None:
            on_code(code_data)
        interval = max(1, int(code_data.get("interval") or 5))
        expires_in = max(1, int(code_data.get("expires_in") or 600))
        deadline = time.monotonic() + expires_in
        while time.monotonic() < deadline:
            try:
                status, token = poll_device_token(
                    client_id,
                    str(code_data["device_code"]),
                    client_secret=client_secret,
                    client=http,
                )
            except ConnectorError:
                sleep(interval)
                continue
            if status == "success":
                _save_token(Path(token_path).expanduser(), token)
                return token
            if status == "pending":
                sleep(interval)
                continue
            if status == "slow_down":
                interval += 5
                sleep(interval)
                continue
            if status == "expired":
                raise ConnectorAuthError(
                    "Trakt device code expired; run `python -m app.cli auth trakt` again"
                )
            if status == "denied":
                raise ConnectorAuthError("Trakt authorization was denied")
            raise ConnectorAuthError(
                f"Trakt device authorization failed: {status}"
            )
        raise ConnectorAuthError(
            "Trakt device authorization timed out; run `python -m app.cli auth trakt` again"
        )
    finally:
        if own:
            http.close()


def _refresh_token(
    client_id: str,
    token: dict[str, Any],
    *,
    client_secret: str | None = None,
    token_path: Path = TOKEN_PATH,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    refresh_token = str(token.get("refresh_token") or "").strip()
    if not refresh_token:
        raise ConnectorAuthError(
            "Trakt token has no refresh token; run `python -m app.cli auth trakt`"
        )
    payload: dict[str, Any] = {
        "refresh_token": refresh_token,
        "client_id": client_id,
        "grant_type": "refresh_token",
        "redirect_uri": REDIRECT_URI,
    }
    secret = (client_secret or "").strip()
    if secret:
        payload["client_secret"] = secret
    own = client is None
    http = client or httpx.Client(timeout=AUTH_TIMEOUT, trust_env=False)
    try:
        response = _post_json(
            http,
            TOKEN_URL,
            payload,
            auth_client_id=client_id,
        )
        if response.status_code >= 400:
            if response.status_code in {400, 401}:
                raise ConnectorAuthError(
                    "Trakt refresh token is invalid or expired; "
                    "run `python -m app.cli auth trakt`"
                )
            raise ConnectorError(
                f"Trakt token refresh returned HTTP {response.status_code}"
            )
        data = response.json()
        if not isinstance(data, dict) or not data.get("access_token"):
            raise ConnectorSchemaError("Trakt token refresh response is invalid")
        refreshed = _token_with_expiry(data)
        _save_token(token_path, refreshed)
        return refreshed
    except httpx.HTTPError as exc:
        raise ConnectorError(f"Trakt token refresh failed: {exc}") from exc
    finally:
        if own:
            http.close()


def get_access_token(
    client_id: str,
    *,
    client_secret: str | None = None,
    token_path: str | Path = TOKEN_PATH,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    path = Path(token_path).expanduser()
    token = _load_token(path)
    if token is None:
        raise ConnectorAuthError(
            "Trakt is not authorized; run `python -m app.cli auth trakt`"
        )
    try:
        expires_at = float(token.get("expires_at") or 0)
    except (TypeError, ValueError):
        expires_at = 0
    if not token.get("access_token") or expires_at <= time.time() + 60:
        return _refresh_token(
            client_id,
            token,
            client_secret=client_secret,
            token_path=path,
            client=client,
        )
    return token


def _poster_url(item: dict[str, Any]) -> str:
    images = item.get("images") if isinstance(item.get("images"), dict) else {}
    posters = images.get("poster") if isinstance(images, dict) else None
    if not isinstance(posters, list) or not posters:
        return ""
    url = str(posters[0] or "").strip()
    if not url:
        return ""
    if url.startswith("//"):
        return f"https:{url}"
    if not url.startswith(("http://", "https://")):
        return f"https://{url}"
    return url


def _runtime_minutes(item: dict[str, Any]) -> float:
    raw = item.get("runtime")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and raw > 0:
        return float(raw)
    return 0.0


def _ids(item: dict[str, Any]) -> dict[str, Any]:
    ids = item.get("ids") if isinstance(item.get("ids"), dict) else {}
    return {
        key: ids.get(key)
        for key in ("trakt", "slug", "imdb", "tmdb", "tvdb")
        if ids.get(key) is not None
    }


def _media_key(item: dict[str, Any], fallback: str) -> str:
    ids = _ids(item)
    if ids.get("trakt") not in (None, ""):
        return f"trakt:{ids['trakt']}"
    if ids.get("slug"):
        return f"slug:{ids['slug']}"
    if ids.get("imdb"):
        return f"imdb:{ids['imdb']}"
    if ids.get("tmdb"):
        return f"tmdb:{ids['tmdb']}"
    title = str(item.get("title") or fallback or "").strip().casefold()
    year = item.get("year") or ""
    return f"title:{title}:{year}"


def _parse_watched_at(value: Any, tz: ZoneInfo) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ConnectorSchemaError("Trakt history watched_at is missing")
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ConnectorSchemaError(f"Invalid Trakt watched_at: {value!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(tz)


def normalize_trakt(
    payload: dict[str, Any],
    *,
    fetched_at: datetime,
    tz: ZoneInfo,
) -> list[EventDraft]:
    del fetched_at
    if payload.get("operation") != OPERATION:
        raise ConnectorSchemaError(
            f"Unknown Trakt operation: {payload.get('operation')!r}"
        )
    raw_movies = payload.get("movies") or []
    raw_episodes = payload.get("episodes") or []
    if not isinstance(raw_movies, list) or not isinstance(raw_episodes, list):
        raise ConnectorSchemaError("Trakt history lists are invalid")

    movie_groups: dict[str, dict[str, Any]] = {}
    for item in raw_movies:
        if not isinstance(item, dict):
            raise ConnectorSchemaError("Trakt movie history item must be an object")
        movie = item.get("movie") if isinstance(item.get("movie"), dict) else {}
        watched_at = _parse_watched_at(item.get("watched_at"), tz)
        key = _media_key(movie, str(movie.get("title") or ""))
        group_key = f"{key}:{watched_at.date().isoformat()}"
        group = movie_groups.setdefault(
            group_key,
            {
                "movie": movie,
                "watched": [],
                "actions": [],
                "key": key,
            },
        )
        group["watched"].append(watched_at)
        action = item.get("action")
        if action:
            group["actions"].append(str(action))

    episode_groups: dict[str, dict[str, Any]] = {}
    for item in raw_episodes:
        if not isinstance(item, dict):
            raise ConnectorSchemaError("Trakt episode history item must be an object")
        show = item.get("show") if isinstance(item.get("show"), dict) else {}
        episode = item.get("episode") if isinstance(item.get("episode"), dict) else {}
        watched_at = _parse_watched_at(item.get("watched_at"), tz)
        show_key = _media_key(show, str(show.get("title") or ""))
        season = episode.get("season")
        episode_number = episode.get("number")
        try:
            season_int = int(season) if season is not None else None
        except (TypeError, ValueError):
            season_int = None
        try:
            episode_int = int(episode_number) if episode_number is not None else None
        except (TypeError, ValueError):
            episode_int = None
        group_key = f"{show_key}:s{season_int}:{watched_at.date().isoformat()}"
        group = episode_groups.setdefault(
            group_key,
            {
                "show": show,
                "season": season_int,
                "watched": [],
                "episodes": {},
                "actions": [],
            },
        )
        group["watched"].append(watched_at)
        if episode_int is not None:
            group["episodes"][episode_int] = episode
        else:
            group["episodes"].setdefault(
                str(episode.get("title") or episode.get("ids", {}).get("trakt") or "?"),
                episode,
            )
        action = item.get("action")
        if action:
            group["actions"].append(str(action))

    events: list[EventDraft] = []
    for group in movie_groups.values():
        movie = group["movie"]
        watched: list[datetime] = group["watched"]
        title = str(movie.get("title") or "Untitled")
        watch_count = len(watched)
        runtime = _runtime_minutes(movie)
        events.append(
            EventDraft(
                kind=EVENT_KIND,
                external_key=f"trakt:movie:{group['key']}:{watched[0].date().isoformat()}",
                occurred_at=max(watched).astimezone(UTC),
                local_date=watched[0].date(),
                title=title,
                details={
                    "media_type": "movie",
                    "series": title,
                    "season": None,
                    "episode": None,
                    "episodes": None,
                    "year": movie.get("year"),
                    "poster_url": _poster_url(movie),
                    "duration_minutes": runtime or None,
                    "watch_minutes": runtime * watch_count if runtime else 0.0,
                    "watch_count": watch_count,
                    "ids": _ids(movie),
                    "watched_at": max(watched).astimezone(UTC).isoformat(),
                    "actions": sorted(set(group["actions"])),
                    "source": SOURCE,
                },
            )
        )

    for group in episode_groups.values():
        show = group["show"]
        season = group["season"]
        watched: list[datetime] = group["watched"]
        episodes = list(group["episodes"].items())
        episode_numbers = sorted(
            int(number) for number in group["episodes"]
            if str(number).isdigit()
        )
        series = str(show.get("title") or "Untitled")
        episode_titles = [
            str(episode.get("title") or "") for _, episode in episodes if episode.get("title")
        ]
        runtime = sum(_runtime_minutes(episode) for _, episode in episodes)
        watch_count = len(episodes)
        events.append(
            EventDraft(
                kind=EVENT_KIND,
                external_key=(
                    f"trakt:episode:{_media_key(show, series)}:s{season}:"
                    f"{watched[0].date().isoformat()}"
                ),
                occurred_at=max(watched).astimezone(UTC),
                local_date=watched[0].date(),
                title=series,
                details={
                    "media_type": "tv",
                    "series": series,
                    "season": season,
                    "episode": episode_numbers[0] if episode_numbers else None,
                    "episode_numbers": episode_numbers,
                    "episode_titles": episode_titles,
                    "episodes": watch_count,
                    "year": show.get("year"),
                    "poster_url": _poster_url(show),
                    "duration_minutes": runtime / watch_count if watch_count and runtime else None,
                    "watch_minutes": runtime,
                    "watch_count": watch_count,
                    "ids": _ids(show),
                    "watched_at": max(watched).astimezone(UTC).isoformat(),
                    "actions": sorted(set(group["actions"])),
                    "source": SOURCE,
                },
            )
        )

    events.sort(key=lambda event: (event.occurred_at, event.external_key))
    return events


class TraktConnector:
    source = SOURCE
    site = SITE
    connector_version = CONNECTOR_VERSION

    def __init__(
        self,
        client_id: str,
        *,
        client_secret: str | None = None,
        token_path: str | Path = TOKEN_PATH,
        timeout: float = 20.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.client_id = client_id.strip()
        if not self.client_id:
            raise ConnectorAuthError("TRAKT_CLIENT_ID is not configured")
        self.client_secret = (client_secret or "").strip() or None
        self.token_path = Path(token_path).expanduser()
        self.timeout = timeout
        self._external_client = client

    def _client(self, token: dict[str, Any]) -> httpx.Client:
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
            "trakt-api-key": self.client_id,
            "trakt-api-version": "2",
            "Authorization": f"Bearer {token.get('access_token', '')}",
        }
        return httpx.Client(
            headers=headers,
            timeout=self.timeout,
            trust_env=False,
        )

    def _fetch_history(
        self,
        client: httpx.Client,
        path: str,
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        page = 1
        while True:
            try:
                response = client.get(
                    f"{API_BASE}{path}",
                    params={
                        "page": page,
                        "limit": 100,
                        "extended": "full",
                    },
                )
            except httpx.HTTPError as exc:
                raise ConnectorError(f"Trakt history request failed: {exc}") from exc
            if response.status_code in {401, 403}:
                raise ConnectorAuthError(
                    "Trakt rejected the access token; run `python -m app.cli auth trakt`"
                )
            if response.status_code == 404:
                return items
            if response.status_code >= 400:
                raise ConnectorError(
                    f"Trakt history returned HTTP {response.status_code}: "
                    f"{response.text[:200]}"
                )
            batch = response.json()
            if not isinstance(batch, list):
                raise ConnectorSchemaError("Trakt history response must be a list")
            items.extend(item for item in batch if isinstance(item, dict))
            try:
                page_count = int(response.headers.get("X-Pagination-Page-Count") or 1)
            except (TypeError, ValueError):
                page_count = 1
            if page >= page_count or not batch:
                break
            page += 1
        return items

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
        token = get_access_token(
            self.client_id,
            client_secret=self.client_secret,
            token_path=self.token_path,
        )
        own = self._external_client is None
        http = self._external_client or self._client(token)
        try:
            movies = self._fetch_history(http, "/sync/history/movies")
            episodes = self._fetch_history(http, "/sync/history/episodes")
        finally:
            if own:
                http.close()
        payload = {
            "operation": OPERATION,
            "fetched_at": at.isoformat(),
            "movies": movies,
            "episodes": episodes,
        }
        digest = hashlib.sha256(
            json.dumps(
                {"movies": movies, "episodes": episodes},
                ensure_ascii=False,
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()[:16]
        return ConnectorPullResult(
            envelopes=[
                RawEnvelope(
                    external_key=f"trakt:history:{digest}",
                    fetched_at=at,
                    payload=payload,
                    connector_version=self.connector_version,
                )
            ],
            meta={
                "operation": OPERATION,
                "movies": len(movies),
                "episodes": len(episodes),
                "token_expires_at": token.get("expires_at"),
            },
        )

    def close(self) -> None:
        return None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
